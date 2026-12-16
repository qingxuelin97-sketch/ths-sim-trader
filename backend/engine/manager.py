from __future__ import annotations

import asyncio
from collections import deque
import math
import os
from pathlib import Path
import random
import time
import uuid
from typing import Any, Callable, Coroutine, Optional

from backend.engine.account import TradingAccount
from backend.engine.alerts import AlertEngine
from backend.engine.analytics import (
    benchmark_index_for_board,
    compute_abnormal_monitor,
    compute_account_tca,
    compute_execution_quality,
    compute_microstructure_analytics,
    compute_trading_journal,
)
from backend.engine.arena import ArenaManager, StrategyBot
from backend.engine.attribution import compute_portfolio_attribution
from backend.engine.chip_profile import compute_chip_distribution
from backend.engine.execution_sim import compute_smart_order_size, simulate_execution_schedules
from backend.engine.kline_campaign import CAMPAIGN_STAGE_LABELS, MarketMainlineRotator, infer_thematic_sector
from backend.engine.kline_trainer import KlineTrainerEngine
from backend.engine.live_book import LiveStockEngine
from backend.engine.microstructure import SimStockEngine
from backend.engine.optimizer import optimize_portfolio
from backend.engine.orderflow import (
    analyze_orderbook_radar_item,
    compute_impact_curve,
    compute_mtf_confluence,
    compute_orderflow_footprint,
)
from backend.engine.recorder import MarketRecorder
from backend.engine.rebalancer import compute_correlation_matrix, compute_rebalance_plan
from backend.engine.regime import (
    compute_key_levels,
    compute_market_regime,
    compute_orb_vwap_item,
    detect_chart_patterns,
)
from backend.engine.reports import (
    build_compliance_report,
    export_audit_csv,
    export_cashflows_csv,
    export_fills_csv,
    export_journal_csv,
)
from backend.engine.risk_factors import (
    compute_pairs_analysis,
    compute_portfolio_stress_test,
    compute_quant_factors,
)
from backend.engine.rotation import compute_alpha_leaderboard, compute_rrg_rotation
from backend.engine.surveillance import ExchangeSurveillanceEngine
from backend.engine.webhooks import AuditAndWebhookHub
from backend.engine.rules import (
    CST,
    calc_fees,
    calc_price_cage,
    calc_price_limits,
    can_cancel_in_phase,
    from_cents,
    get_cn_market_status,
    get_market_board_limit,
    is_call_auction_phase,
    is_market_index_symbol,
    normalize_symbol,
    now_cn_str,
    round_price,
    supports_after_hours_fixed,
    to_cents,
    validate_buy_quantity,
    validate_continuous_orderbook,
    validate_sell_quantity,
)
from backend.feed.ashare_feed import AShareFeedClient
from backend.models import (
    AbnormalMonitorResponse,
    AccountSnapshot,
    AccountTcaResponse,
    AdlPoint,
    AlertRuleCreateRequest,
    AlertRuleRecord,
    AlgoTaskRecord,
    ArenaHistoryResponse,
    ArenaStatusResponse,
    AuctionStateResponse,
    BasketLegResult,
    BasketOrderRequest,
    BasketOrderResponse,
    BuyToCoverRequest,
    CapitalFlowResponse,
    CatalystShockRequest,
    CatalystShockResponse,
    ChipProfileResponse,
    CircuitBreakerConfigRequest,
    CircuitBreakerStatusResponse,
    CompanyFinancialsResponse,
    CorporateActionPreviewResponse,
    FinancialHealthSummary,
    CorrelationMatrixRequest,
    CorrelationMatrixResponse,
    CreateBoardSniperRequest,
    CreateConditionalOrderRequest,
    CreateGridRequest,
    CreateOcoOrderRequest,
    CreatePairsAlgoRequest,
    CreatePovRequest,
    CreateSniperRequest,
    CreateSubAccountRequest,
    CreateTrailingStopRequest,
    CreateTwapRequest,
    CreateVwapRequest,
    EmotionCycleResponse,
    ExecutionQualityResponse,
    CorrelationFidelityResponse,
    CorrelationPairItem,
    FactorLoadingItem,
    IntradayRegimeBucketComparison,
    IntradayRegimeProfileResponse,
    ReturnFactsSnapshot,
    StylizedFactsItem,
    StylizedFactsResponse,
    FidelityHistoryPoint,
    FidelityHistoryResponse,
    HydratedHotStockItem,
    HydrateHotStocksRequest,
    HydrateHotStocksResponse,
    ImpactCurveResponse,
    ImpactMatrixRequest,
    ImpactMatrixResponse,
    ImpactMatrixRow,
    ImpactTierSummary,
    IntradayPoint,
    KlineBar,
    KlineCampaignResponse,
    LiquidityProfile,
    LiveCalibrationReportResponse,
    LiveCalibrationRequest,
    LiveCalibrationSymbolDiff,
    LiveMarketWindResponse,
    LiveNewsItem,
    LiveOrderbookRadarItem,
    LiveOrderbookRadarResponse,
    LiveSectorWindItem,
    LiveWindSyncRequest,
    MarginAndLhbResponse,
    MarginLiquidationRequest,
    MarginLiquidationResponse,
    MarketBreadthSnapshot,
    MarketKlineAuditResponse,
    MarketMainlineResponse,
    MarketMode,
    MicrostructureAnalyticsResponse,
    OrbScannerItem,
    OrbScannerResponse,
    OrderBookSnapshot,
    OrderbookFidelityItem,
    OrderbookFidelityResponse,
    OrderflowTacticalResponse,
    MarketTacticalScannerResponse,
    SetCampaignStageRequest,
    TacticalScannerItem,
    OrderPreviewResponse,
    OrderRecord,
    OrderStatus,
    OrderType,
    PairsAnalyzeRequest,
    PairsAnalyzeResponse,
    PlaceOrderRequest,
    PortfolioStressTestResponse,
    QuantFactorsResponse,
    ModifyAlgoTaskRequest,
    RadarAlertItem,
    RadarAlertsResponse,
    RealismAutoHealConfigRequest,
    RealismHealResponse,
    RealismHistoryPoint,
    RealismHistoryResponse,
    RealismPillarScore,
    RealismScorecardResponse,
    RebalanceRequest,
    RebalanceResponse,
    RecordingSessionSummary,
    RecordingStartRequest,
    RecordingStatusResponse,
    ReplayStepRequest,
    ReplayStepResponse,
    ScenarioType,
    ScreenerHit,
    ScreenerRequest,
    ScreenerResponse,
    SectorContagionResponse,
    SectorFlowsResponse,
    SectorLeaderInfo,
    SectorPeerContagionItem,
    SessionPhase,
    ShortActionResponse,
    ShortBookResponse,
    ShortlineRadarEvent,
    ShortlineRadarResponse,
    ShortSellRequest,
    Side,
    SimBreadthBucket,
    SimControlRequest,
    SimMarketBreadthResponse,
    CorporateCatalystSummary,
    SimulateDaysEquityPoint,
    SimulateDaysRequest,
    SimulateDaysResponse,
    SimulateDaysSymbolSummary,
    SmartOrderSizeRequest,
    SmartOrderSizeResponse,
    StockMeta,
    StreakLadderResponse,
    SubAccountSummary,
    SubAccountsListResponse,
    SurveillanceConfigRequest,
    SurveillanceStatusResponse,
    SurveillanceViolationEvent,
    SyncLiveIntradayRequest,
    TapeFidelityItem,
    TapeFidelityResponse,
    TrainerActionRequest,
    TrainerSessionResponse,
    TrainerStartRequest,
    TriggeredAlgoSummary,
    SyncLiveIntradayResponse,
    SystemMetricsResponse,
    TickTrade,
    TradingJournalResponse,
    TriggerTacticalPlayRequest,
)


DEFAULT_STOCKS: list[dict[str, Any]] = [
    {"symbol": "sh600519", "name": "贵州茅台", "sector": "白酒消费", "prev_close": 1481.78, "base_lots": 26, "float_cap_yi": 18500.0, "daily_turnover_yi": 44.0},
    {"symbol": "sz300750", "name": "宁德时代", "sector": "新能源", "prev_close": 212.80, "base_lots": 180, "float_cap_yi": 9000.0, "daily_turnover_yi": 75.0},
    {"symbol": "sz000001", "name": "平安银行", "sector": "大金融", "prev_close": 12.11, "base_lots": 1200, "float_cap_yi": 2350.0, "daily_turnover_yi": 12.0},
    {"symbol": "sz300059", "name": "东方财富", "sector": "大金融", "prev_close": 18.48, "base_lots": 1100, "float_cap_yi": 2600.0, "daily_turnover_yi": 45.0},
    {"symbol": "sh688981", "name": "中芯国际", "sector": "半导体", "prev_close": 132.09, "base_lots": 190, "float_cap_yi": 2600.0, "daily_turnover_yi": 55.0},
    {"symbol": "sz002594", "name": "比亚迪", "sector": "新能源", "prev_close": 73.85, "base_lots": 260, "float_cap_yi": 4200.0, "daily_turnover_yi": 35.0},
    {"symbol": "sh601127", "name": "赛力斯", "sector": "新能源", "prev_close": 40.09, "base_lots": 280, "float_cap_yi": 1300.0, "daily_turnover_yi": 25.0},
    {"symbol": "sh688256", "name": "寒武纪-U", "sector": "半导体", "prev_close": 1089.95, "base_lots": 22, "float_cap_yi": 4500.0, "daily_turnover_yi": 48.0},
    {"symbol": "sh600036", "name": "招商银行", "sector": "大金融", "prev_close": 41.99, "base_lots": 500, "float_cap_yi": 8600.0, "daily_turnover_yi": 26.0},
    {"symbol": "sz002230", "name": "科大讯飞", "sector": "人工智能", "prev_close": 36.54, "base_lots": 240, "float_cap_yi": 800.0, "daily_turnover_yi": 20.0},
]

DEFAULT_INDICES: list[dict[str, Any]] = [
    {"symbol": "sh000001", "name": "上证指数", "last_price": 3664.02, "prev_close": 3667.80, "change": -3.78, "change_pct": -0.10},
    {"symbol": "sz399001", "name": "深证成指", "last_price": 11035.20, "prev_close": 11062.80, "change": -27.60, "change_pct": -0.25},
    {"symbol": "sz399006", "name": "创业板指", "last_price": 2464.51, "prev_close": 2484.30, "change": -19.79, "change_pct": -0.80},
    {"symbol": "sh000688", "name": "科创50", "last_price": 1383.20, "prev_close": 1397.70, "change": -14.50, "change_pct": -1.04},
    {"symbol": "sh000300", "name": "沪深300", "last_price": 4059.93, "prev_close": 4076.20, "change": -16.27, "change_pct": -0.40},
    {"symbol": "bj899050", "name": "北证50", "last_price": 879.50, "prev_close": 880.00, "change": -0.50, "change_pct": -0.06},
]

WsBroadcastCallback = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class MarketManager:
    """
    Central coordinator for dual-mode (LIVE real A-share + SIM institutional microstructure) simulator.
    Enforces:
    - Real A-share Exchange Session Clock & Call Auction matching (with 09:20-09:25 & 14:57-15:00 cancel lock!)
    - Comprehensive Registration System 2% Price Cage (全面注册制价格笼子)
    - STAR Market (>=200 + 1 share increment) & Main Board (100-share lot) rules
    - Configurable exchange network latency (0ms / 40ms / 180ms / 500ms) reproducing race-condition slippage
    - Sector co-movement factor across correlated A-share sectors
    - Iceberg orders & Level-2 Bid1/Ask1 individual queue visibility
    """

    def __init__(self, persist_path: Optional[Path] = None) -> None:
        self.feed = AShareFeedClient()
        self.account = TradingAccount(initial_cash=1_000_000.0)
        self.active_account_id: str = "default"
        self.accounts: dict[str, TradingAccount] = {"default": self.account}
        self.account_labels: dict[str, str] = {"default": "主交易账户"}
        self.persist_path: Optional[Path] = persist_path
        self.sub_accounts_dir: Optional[Path] = (
            persist_path.parent / "accounts" if persist_path is not None else None
        )
        self.watchlist_path: Optional[Path] = (
            persist_path.parent / "watchlist.json" if persist_path is not None else None
        )
        self.algo_path: Optional[Path] = (
            persist_path.parent / "algo_tasks.json" if persist_path is not None else None
        )
        self._last_save_ts: float = 0.0
        if self.persist_path is not None:
            self.account.load_from_file(self.persist_path)
            self._load_sub_accounts()

        self.mode: MarketMode = MarketMode.SIM
        self.paused: bool = False
        self.speed: float = 1.0
        self.allow_live_after_hours: bool = False
        self.price_cage_enabled: bool = True
        self.risk_enabled: bool = False
        self.max_single_position_pct: float = 40.0
        self.max_daily_loss_pct: float = 5.0
        # Account-level Institutional Circuit Breaker & Anti-Runaway Order Storm Kill-Switch (opt-in)
        self.cb_enabled: bool = False
        self.cb_max_drawdown_pct: float = 8.0
        self.cb_max_daily_loss_pct: float = 4.0
        self.cb_max_orders_per_minute: int = 30
        self.cb_kill_switch_active: bool = False
        self.cb_auto_cancel_open_on_trip: bool = True
        self.cb_auto_pause_algos_on_trip: bool = True
        self.cb_tripped: bool = False
        self.cb_trip_reason: str = ""
        self.cb_tripped_at: Optional[float] = None
        self._order_timestamps_60s: deque[float] = deque(maxlen=600)
        self.latency_ms: int = 0
        self.active_symbol: str = "sh600519"

        self.metas: dict[str, StockMeta] = {}
        self.sim_engines: dict[str, SimStockEngine] = {}
        self.live_engines: dict[str, LiveStockEngine] = {}
        self.watchlist: list[str] = []
        self.indices: dict[str, dict[str, Any]] = {idx["symbol"]: dict(idx) for idx in DEFAULT_INDICES}
        self._kline_cache: dict[tuple[str, str], tuple[float, list[KlineBar]]] = {}
        self._financials_cache: dict[str, tuple[float, CompanyFinancialsResponse]] = {}
        self._capital_flow_cache: dict[str, tuple[float, CapitalFlowResponse]] = {}
        self._lhb_margin_cache: dict[str, tuple[float, MarginAndLhbResponse]] = {}
        self._sector_flows_cache: dict[str, tuple[float, SectorFlowsResponse]] = {}
        self._calendar_cache: dict[str, tuple[float, Any]] = {}
        self._hot_rank_cache: tuple[float, Any] = (0.0, None)
        self._vol_profile_cache: dict[str, tuple[float, Any]] = {}
        self._news_cache: tuple[float, list[LiveNewsItem]] = (0.0, [])
        self._breadth_cache: tuple[float, Optional[MarketBreadthSnapshot]] = (0.0, None)
        self.algo_tasks: dict[str, AlgoTaskRecord] = {}
        self.algo_sequence: list[str] = []
        self._idempotency_map: dict[str, str] = {}
        self._basket_idempotency: dict[str, BasketOrderResponse] = {}
        self.started_at: float = time.time()
        self.default_stp_mode: str = "REJECT_NEW"
        self.sim_ticks_processed: int = 0
        self.stp_events_count: int = 0
        self._symbol_locks: dict[str, tuple[Optional[asyncio.AbstractEventLoop], asyncio.Lock]] = {}
        self.hub = AuditAndWebhookHub(
            persist_path=(persist_path.parent / "webhooks.json" if persist_path is not None else None)
        )
        self.recorder = MarketRecorder(
            recordings_dir=(persist_path.parent / "recordings" if persist_path is not None else None)
        )
        self.alerts = AlertEngine(
            persist_path=(persist_path.parent / "alerts.json" if persist_path is not None else None)
        )
        self.surveillance = ExchangeSurveillanceEngine()
        self._load_algo_tasks()

        self._ws_callbacks: dict[WsBroadcastCallback, str] = {}
        self._ws_channels: dict[WsBroadcastCallback, Optional[set[str]]] = {}
        self._tasks: list[asyncio.Task[Any]] = []
        self._running: bool = False
        self._live_connected: bool = False
        self._last_live_sync_ts: float = 0.0
        self._live_auto_cal_enabled: bool = True
        self._last_live_cal_ts: Optional[float] = None
        self._last_live_cal_poll_ts: float = 0.0
        self.mirror_live_wind: bool = True
        self.live_shadow_enabled: bool = False
        self.live_shadow_strength: float = 0.25
        self._live_market_drift_bias: float = 0.0
        self._live_sector_drift_map: dict[str, float] = {}
        self._live_hot_concepts: list[str] = []
        self._live_wind_snapshot: Optional[LiveMarketWindResponse] = None
        self._last_live_wind_poll_ts: float = 0.0
        self._streak_ladder_cache: tuple[float, Optional[StreakLadderResponse]] = (0.0, None)
        self._live_broken_board_rate_pct: float = 25.0
        self._fidelity_history: deque[FidelityHistoryPoint] = deque(maxlen=80)
        self._realism_history: deque[RealismHistoryPoint] = deque(maxlen=120)
        self._realism_auto_heal_enabled: bool = True
        self._realism_drift_threshold: float = 78.0
        self._realism_watchdog_interval_sec: float = 180.0
        self._realism_auto_heal_count: int = 0
        self._last_realism_check_ts: float = 0.0
        self._last_realism_heal_ts: float = 0.0
        self._last_auto_heal_summary: str = ""
        self._realism_watchdog_task: Optional[asyncio.Task[Any]] = None
        self._last_live_facts_poll_ts: float = 0.0
        self._live_facts_task: Optional[asyncio.Task[Any]] = None
        # Multi-Day A-Share Sector Mainline Rotation & Tech-vs-Defensive Seesaw Engine
        self.mainline_rotator: MarketMainlineRotator = MarketMainlineRotator()
        self.kline_trainer: KlineTrainerEngine = KlineTrainerEngine(
            persist_path=(persist_path.parent / "trainer_history.json" if persist_path is not None else None)
        )
        if "PYTEST_CURRENT_TEST" not in os.environ:
            self.mainline_rotator.randomize_session()
        self._adl_history: deque[AdlPoint] = deque(maxlen=60)
        self._adl_cumulative: int = 0
        # Empirical Multi-Factor Co-Movement Model (Market + A-Share Seesaw Style + Sector Factors)
        self._factor_source: str = "PRIOR"
        self._factor_loadings: dict[str, list[float]] = {}
        self._sector_factor_weights: dict[str, float] = {}
        self._factor_explained_var: list[float] = [0.24, 0.11, 0.06]
        self._live_corr_matrix: dict[tuple[str, str], float] = {}
        self._live_corr_aligned_mins: int = 0
        self._pending_factor_z: dict[str, tuple[float, int]] = {}

        self.demo_bot_enabled: bool = False
        self.demo_bot_symbol: str = "sz300059"
        self.arena = ArenaManager(initial_cash=1_000_000.0)
        self._demo_bot_rng = random.Random(42)
        self._sector_rng = random.Random(2026)

        for item in DEFAULT_STOCKS:
            self._register_stock_sync(
                item["symbol"],
                item["name"],
                item["prev_close"],
                item["base_lots"],
                sector=item.get("sector", "综合"),
                float_cap_yi=float(item.get("float_cap_yi", 0.0)),
                daily_turnover_yi=float(item.get("daily_turnover_yi", 0.0)),
            )
        self._refresh_prior_factors()

    def _register_stock_sync(
        self,
        symbol: str,
        name: str,
        prev_close: float,
        base_lots: int = 120,
        sector: str = "综合",
        float_cap_yi: float = 0.0,
        daily_turnover_yi: float = 0.0,
    ) -> StockMeta:
        sym = normalize_symbol(symbol)
        if sym in self.metas:
            return self.metas[sym]
        mkt, board, lpct = get_market_board_limit(sym, name)
        ld, lu = calc_price_limits(prev_close, lpct)
        meta = StockMeta(
            symbol=sym,
            code=sym[2:],
            name=name,
            market=mkt,
            board=board,
            sector=sector,
            limit_pct=lpct,
            prev_close=round_price(prev_close),
            limit_up=lu,
            limit_down=ld,
            lot_size=100,
            base_liquidity_lots=base_lots,
            float_cap_yi=float_cap_yi,
            daily_turnover_yi=daily_turnover_yi,
        )
        self.metas[sym] = meta
        self.sim_engines[sym] = SimStockEngine(meta.model_copy())
        self.live_engines[sym] = LiveStockEngine(meta.model_copy())
        if sym not in self.watchlist and not is_market_index_symbol(sym, name):
            self.watchlist.append(sym)
        return meta

    def _enrich_thematic_sector(self, sym: str) -> str:
        """Promote placeholder '综合' stocks into real A-share thematic sectors once concept_tags/name are known."""
        meta = self.metas.get(sym)
        if not meta:
            return "综合"
        resolved = infer_thematic_sector(meta.sector or "综合", meta.concept_tags, meta.name)
        if resolved and resolved != meta.sector:
            meta.sector = resolved
        return meta.sector or "综合"

    async def ensure_symbol(self, raw_symbol: str) -> StockMeta:
        sym = normalize_symbol(raw_symbol)
        if sym in self.metas:
            return self.metas[sym]

        quotes = await self.feed.fetch_quotes_batch([sym])
        q = quotes.get(sym)
        if not q:
            await asyncio.sleep(0.35)
            quotes = await self.feed.fetch_quotes_batch([sym])
            q = quotes.get(sym)
        if q:
            meta = self._register_stock_sync(
                sym,
                q.name or sym,
                q.prev_close,
                base_lots=max(3, int(200_000 / (max(0.5, q.last_price) * 100))),
                float_cap_yi=q.float_cap_yi,
                daily_turnover_yi=round(q.total_turnover / 1e8, 3) if q.total_turnover > 0 else 0.0,
            )
            self._enrich_thematic_sector(sym)
            self.live_engines[sym].on_quote(q)
            await self._hydrate_symbol_history(sym)
            live_snap = self.live_engines[sym].snapshot()
            self.sim_engines[sym].seed_from_live_data(
                last_price=q.last_price,
                prev_close=q.prev_close,
                open_price=q.open_price,
                high_price=q.high_price,
                low_price=q.low_price,
                asks=live_snap.asks,
                bids=live_snap.bids,
                intraday=self.live_engines[sym].intraday or None,
                klines_1d=self.live_engines[sym].klines_1d or None,
                klines_5m=self.live_engines[sym].klines_5m or None,
                klines_15m=self.live_engines[sym].klines_15m or None,
                total_vol_shares=q.total_volume_shares,
                total_turnover=q.total_turnover,
                outer_lots=q.outer_lots,
                inner_lots=q.inner_lots,
                pe_ttm=q.pe_ttm,
                pb=q.pb,
                market_cap_yi=q.market_cap_yi,
                float_cap_yi=q.float_cap_yi,
                limit_up=q.limit_up,
                limit_down=q.limit_down,
                volume_ratio=q.volume_ratio,
            )
            # Instant full-stack multi-factor correlation registration for newly searched A-shares!
            self._refresh_prior_factors()
            if len(self.live_engines[sym].intraday) >= 25:
                live_ready = [s for s, le in self.live_engines.items() if len(le.intraday) >= 25]
                if len(live_ready) >= 4:
                    try:
                        self.fit_factor_model_from_live_intraday(live_ready[:24])
                    except Exception:
                        pass
            self._save_watchlist()
            return meta
        raise ValueError(f"无法获取股票 {sym} 的行情数据，请确认代码是否正确")

    def _save_watchlist(self) -> None:
        if self.watchlist_path is None:
            return
        try:
            default_syms = {d["symbol"] for d in DEFAULT_STOCKS}
            custom = [
                s for s in self.watchlist
                if s not in default_syms and not is_market_index_symbol(s, self.metas[s].name if s in self.metas else "")
            ]
            self.watchlist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.watchlist_path.with_suffix(".json.tmp")
            import json as _json
            tmp.write_text(_json.dumps({"custom_symbols": custom}, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.watchlist_path)
        except Exception:
            pass

    def _load_saved_custom_symbols(self) -> list[str]:
        if self.watchlist_path is None or not self.watchlist_path.exists():
            return []
        try:
            import json as _json
            raw = _json.loads(self.watchlist_path.read_text(encoding="utf-8"))
            syms = raw.get("custom_symbols") if isinstance(raw, dict) else []
            out: list[str] = []
            for s in syms:
                if isinstance(s, str) and len(s) >= 6:
                    ns = normalize_symbol(s)
                    if not is_market_index_symbol(ns):
                        out.append(ns)
            return out
        except Exception:
            return []

    async def remove_from_watchlist(self, raw_symbol: str) -> dict[str, Any]:
        sym = normalize_symbol(raw_symbol)
        if sym not in self.watchlist:
            raise ValueError(f"自选列表不存在 {sym}")
        if len(self.watchlist) <= 2:
            raise ValueError("自选池至少需保留 2 只标的")
        pos = self.account.positions.get(sym)
        if pos and pos.total_qty > 0:
            raise ValueError(f"当前持有 {sym} ({pos.total_qty // 100}手)，请先清仓再移出自选")
        active_ords = self.account.get_orders(active_only=True, symbol=sym)
        if active_ords:
            raise ValueError(f"{sym} 存在未撤活动委托，请先撤单再移出自选")
        self.watchlist = [s for s in self.watchlist if s != sym]
        if self.active_symbol == sym:
            self.active_symbol = self.watchlist[0]
        self._save_watchlist()
        await self._broadcast_state_frame(include_account=False)
        return {"removed": sym, "active_symbol": self.active_symbol, "watchlist_count": len(self.watchlist)}

    async def _hydrate_symbol_history(self, sym: str) -> None:
        intraday, k1d, k5m, k15m = await asyncio.gather(
            self.feed.fetch_intraday(sym),
            self.feed.fetch_klines(sym, "1d", 80),
            self.feed.fetch_klines(sym, "5m", 80),
            self.feed.fetch_klines(sym, "15m", 80),
            return_exceptions=True,
        )
        live = self.live_engines.get(sym)
        if not live:
            return
        if isinstance(intraday, list) and intraday:
            live.intraday = intraday
        if isinstance(k1d, list) and k1d:
            live.klines_1d = k1d
        if isinstance(k5m, list) and k5m:
            live.klines_5m = k5m
        if isinstance(k15m, list) and k15m:
            live.klines_15m = k15m
        # Dedicated per-stock real volume profile (Tencent tick cadence/lot distribution + 20D ADV + 同花顺人气榜)
        try:
            await self.get_stock_volume_profile_async(sym, klines_override=(live.klines_1d or None))
        except Exception:
            pass

    def subscribe_ws(self, cb: WsBroadcastCallback, symbol: Optional[str] = None) -> None:
        self._ws_callbacks[cb] = normalize_symbol(symbol) if symbol else self.active_symbol
        self._ws_channels[cb] = None  # None = legacy full broadcast (100% backward compatible)

    def update_ws_symbol(self, cb: WsBroadcastCallback, symbol: str) -> None:
        if cb in self._ws_callbacks:
            self._ws_callbacks[cb] = normalize_symbol(symbol)

    def update_ws_channels(self, cb: WsBroadcastCallback, channels: Optional[list[str]]) -> list[str]:
        if cb not in self._ws_callbacks:
            return []
        if not channels or "*" in channels:
            self._ws_channels[cb] = None
            return ["*"]
        valid = {"orderbook", "ticks", "watchlist", "indices", "intraday", "account", "orders", "fills", "algos", "arena", "microstructure"}
        chosen = {str(c).lower().strip() for c in channels if str(c).lower().strip() in valid}
        self._ws_channels[cb] = chosen or None
        return sorted(chosen) if chosen else ["*"]

    def unsubscribe_ws(self, cb: WsBroadcastCallback) -> None:
        self._ws_callbacks.pop(cb, None)
        self._ws_channels.pop(cb, None)

    async def _broadcast_state_frame(self, include_account: bool = False) -> None:
        if not self._ws_callbacks:
            return
        watchlist_rows = self.get_watchlist_summary()
        indices_list = list(self.indices.values())
        acct_dump = self.get_account_snapshot().model_dump() if include_account else None
        orders_dump = [o.model_dump() for o in self.account.get_orders()[:120]] if include_account else None
        fills_dump = [f.model_dump() for f in self.account.fills[:120]] if include_account else None
        logs_dump = [m.model_dump() for m in self.account.model_logs[:80]] if include_account else None
        algos_dump = [t.model_dump() for t in self.get_algo_tasks()[:60]] if include_account else None
        arena_dump = self.arena.snapshot(self).model_dump() if include_account else None

        # Cache per-symbol orderbook/ticks/microstructure so multi-tab clients viewing DIFFERENT stocks each receive live frames!
        sym_cache: dict[str, tuple[dict[str, Any], list[dict[str, Any]], Any]] = {}
        ms_cache: dict[str, dict[str, Any]] = {}
        dead: list[WsBroadcastCallback] = []
        for cb, sub_sym in list(self._ws_callbacks.items()):
            sym = sub_sym if sub_sym in self.metas else self.active_symbol
            ch = self._ws_channels.get(cb)  # None -> legacy full frame
            if sym not in sym_cache:
                snap = self.get_orderbook(sym)
                ticks = [t.model_dump() for t in self.get_ticks(sym, limit=60)]
                intra = self.get_intraday(sym)
                sym_cache[sym] = (snap.model_dump(), ticks, intra[-1].model_dump() if intra else None)
            ob_d, ticks_d, intra_tail = sym_cache[sym]
            payload: dict[str, Any] = {
                "type": "tick_frame",
                "mode": self.mode.value,
                "paused": self.paused,
                "speed": self.speed,
                "latency_ms": self.latency_ms,
                "price_cage_enabled": self.price_cage_enabled,
                "live_connected": self._live_connected,
                "demo_bot_enabled": self.demo_bot_enabled,
                "active_symbol": sym,
            }
            if ch is None or "orderbook" in ch:
                payload["orderbook"] = ob_d
            if ch is None or "ticks" in ch:
                payload["ticks"] = ticks_d
            if ch is None or "watchlist" in ch:
                payload["watchlist"] = watchlist_rows
            if ch is None or "indices" in ch:
                payload["indices"] = indices_list
            if ch is None or "intraday" in ch:
                payload["intraday_tail"] = intra_tail
            if ch is not None and "microstructure" in ch:
                if sym not in ms_cache:
                    ms_obj = self.get_microstructure_analytics(sym)
                    ms_cache[sym] = {
                        "obi_l1": ms_obj.obi_l1,
                        "obi_l5": ms_obj.obi_l5,
                        "obi_l10": ms_obj.obi_l10,
                        "microprice": ms_obj.microprice,
                        "microprice_skew_bps": ms_obj.microprice_skew_bps,
                        "spread_bps": ms_obj.spread_bps,
                        "vpin_toxicity": ms_obj.vpin_toxicity,
                        "band_1pct_rmb": ms_obj.band_1pct_rmb,
                    }
                payload["microstructure"] = ms_cache[sym]
            if include_account:
                if ch is None or "account" in ch:
                    payload["account"] = acct_dump
                if ch is None or "orders" in ch:
                    payload["orders"] = orders_dump
                if ch is None or "fills" in ch:
                    payload["fills"] = fills_dump
                if ch is None or "account" in ch:
                    payload["model_logs"] = logs_dump
                if ch is None or "algos" in ch:
                    payload["algo_tasks"] = algos_dump
                if ch is None or "arena" in ch:
                    payload["arena"] = arena_dump
            try:
                await cb(payload)
            except Exception:
                dead.append(cb)
        for d in dead:
            self._ws_callbacks.pop(d, None)
            self._ws_channels.pop(d, None)

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        await self._bootstrap_live_quotes()
        self._tasks.extend(
            [
                asyncio.create_task(self._sim_loop(), name="sim_loop"),
                asyncio.create_task(self._live_poll_loop(), name="live_poll_loop"),
                asyncio.create_task(self._demo_bot_loop(), name="demo_bot_loop"),
            ]
        )

    def _load_sub_accounts(self) -> None:
        if self.sub_accounts_dir is None or not self.sub_accounts_dir.exists():
            return
        for f in self.sub_accounts_dir.glob("*.json"):
            aid = f.stem
            if not aid or aid == "default":
                continue
            acct = TradingAccount(initial_cash=1_000_000.0)
            if acct.load_from_file(f):
                self.accounts[aid] = acct
                self.account_labels.setdefault(aid, aid)

    def _save_state(self, force: bool = False) -> None:
        if self.persist_path is None:
            return
        now = time.time()
        if not force and (now - self._last_save_ts) < 1.0:
            return
        try:
            self.accounts["default"].save_to_file(self.persist_path)
            if self.sub_accounts_dir is not None and len(self.accounts) > 1:
                self.sub_accounts_dir.mkdir(parents=True, exist_ok=True)
                for aid, acct in self.accounts.items():
                    if aid != "default":
                        acct.save_to_file(self.sub_accounts_dir / f"{aid}.json")
            self._last_save_ts = now
        except Exception:
            pass

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._save_state(force=True)
        await self.feed.close()

    def _update_indices_from_quotes(self, quotes: dict[str, Any]) -> None:
        for sym in list(self.indices.keys()):
            q = quotes.get(sym)
            if q and q.last_price > 0 and q.prev_close > 0:
                chg = round(q.last_price - q.prev_close, 2)
                pct = round((chg / q.prev_close) * 100.0, 2)
                self.indices[sym] = {
                    "symbol": sym,
                    "name": q.name or self.indices[sym]["name"],
                    "last_price": round(q.last_price, 2),
                    "prev_close": round(q.prev_close, 2),
                    "high_price": round(q.high_price, 2),
                    "low_price": round(q.low_price, 2),
                    "total_turnover": round(q.total_turnover, 2),
                    "change": chg,
                    "change_pct": pct,
                }

    async def _bootstrap_live_quotes(self) -> None:
        if self._live_connected and self._last_live_sync_ts > 0 and (time.time() - self._last_live_sync_ts) < 90.0:
            return
        try:
            # Reload user's persisted custom watchlist symbols (e.g. ST华谊/ST易购) before fetching quotes
            saved_custom = [s for s in self._load_saved_custom_symbols() if s not in self.metas]
            all_syms = self.watchlist + saved_custom + list(self.indices.keys())
            quotes = await self.feed.fetch_quotes_batch(all_syms)
            if quotes:
                for csym in saved_custom:
                    cq = quotes.get(csym)
                    if cq:
                        self._register_stock_sync(
                            csym,
                            cq.name or csym,
                            cq.prev_close,
                            base_lots=max(3, int(200_000 / (max(0.5, cq.last_price) * 100))),
                            float_cap_yi=cq.float_cap_yi,
                            daily_turnover_yi=round(cq.total_turnover / 1e8, 3) if cq.total_turnover > 0 else 0.0,
                        )
                self._live_connected = True
                self._last_live_sync_ts = time.time()
                self._update_indices_from_quotes(quotes)
                await self._hydrate_symbol_history(self.active_symbol)
                for sym, q in quotes.items():
                    if sym not in self.live_engines:
                        continue
                    self.live_engines[sym].on_quote(q)
                    live_snap = self.live_engines[sym].snapshot()
                    self.sim_engines[sym].seed_from_live_data(
                        last_price=q.last_price,
                        prev_close=q.prev_close,
                        open_price=q.open_price,
                        high_price=q.high_price,
                        low_price=q.low_price,
                        asks=live_snap.asks,
                        bids=live_snap.bids,
                        intraday=self.live_engines[sym].intraday or None,
                        klines_1d=self.live_engines[sym].klines_1d or None,
                        klines_5m=self.live_engines[sym].klines_5m or None,
                        klines_15m=self.live_engines[sym].klines_15m or None,
                        total_vol_shares=q.total_volume_shares,
                        total_turnover=q.total_turnover,
                        outer_lots=q.outer_lots,
                        inner_lots=q.inner_lots,
                        pe_ttm=q.pe_ttm,
                        pb=q.pb,
                        market_cap_yi=q.market_cap_yi,
                        float_cap_yi=q.float_cap_yi,
                        limit_up=q.limit_up,
                        limit_down=q.limit_down,
                        volume_ratio=q.volume_ratio,
                    )
                # Synchronize EVERY watchlist SIM engine onto the exact same boot clock as active_symbol
                # (eliminates the 45-min boot offset where only active_symbol rolled to 09:30 while peers stayed at 10:15!)
                anchor_sim = self.sim_engines.get(self.active_symbol)
                if anchor_sim is not None:
                    anchor_clk = anchor_sim.sim_clock
                    for s_sym, s_eng in self.sim_engines.items():
                        if s_sym != self.active_symbol:
                            s_eng.sim_clock = anchor_clk
                            s_eng._last_bar_minute = anchor_clk.minute
                            if s_eng._sim_session_bars_1m:
                                s_eng._sim_session_bars_1m[-1].time = anchor_clk.strftime("%Y-%m-%d %H:%M")
                bg_h = asyncio.create_task(self._hydrate_rest_history(), name="hydrate_rest_history")
                self._tasks.append(bg_h)
        except Exception:
            self._live_connected = False

    async def _hydrate_rest_history(self) -> None:
        sem = asyncio.Semaphore(5)

        async def _one(sym: str) -> None:
            async with sem:
                try:
                    await self._hydrate_symbol_history(sym)
                    live = self.live_engines.get(sym)
                    sim = self.sim_engines.get(sym)
                    if live and sim:
                        if live.intraday:
                            sim.intraday = list(live.intraday)
                            sim._calibrate_empirical_intraday_curve(sim.intraday)
                            if len(live.intraday) >= 20:
                                sim.apply_live_stylized_facts(live.intraday)
                        if live.klines_1d:
                            sim.klines_1d = list(live.klines_1d)
                            sim._calibrate_from_klines(sim.klines_1d)
                        if live.klines_5m:
                            sim.klines_5m = list(live.klines_5m)
                        if live.klines_15m:
                            sim.klines_15m = list(live.klines_15m)
                except Exception:
                    pass

        targets = [s for s in list(self.watchlist) if s != self.active_symbol]
        # Launch empirical Tencent tick-size / sign-persistence DNA hydration for Core-14 stocks IN PARALLEL with history
        # (never blocked behind 34-stock historical fetches!) so live tape & Markov ACF1 calibration engage right at boot!
        vp_sem = asyncio.Semaphore(5)

        async def _vp_one(sym: str) -> None:
            async with vp_sem:
                try:
                    await self.get_stock_volume_profile_async(sym, refresh=False)
                except Exception:
                    pass

        async def _run_vp_batch() -> None:
            await asyncio.gather(*(_vp_one(s) for s in list(self.watchlist)[:14]), return_exceptions=True)

        vp_task = asyncio.create_task(_run_vp_batch(), name="hydrate_core_volume_profiles")
        if targets:
            await asyncio.gather(*(_one(s) for s in targets))
            live_ready = [s for s in self.watchlist if s in self.live_engines and len(self.live_engines[s].intraday) >= 25]
            if len(live_ready) >= 4:
                try:
                    self.fit_factor_model_from_live_intraday(live_ready[:24])
                except Exception:
                    pass
            await vp_task
            # Hydrate live EastMoney margin financing crowding for top 6 liquid margin-eligible core stocks
            mg_sem = asyncio.Semaphore(3)

            async def _mg_one(sym: str) -> None:
                async with mg_sem:
                    try:
                        await self.get_margin_and_lhb_async(sym)
                    except Exception:
                        pass

            await asyncio.gather(*(_mg_one(s) for s in list(self.watchlist)[:6]))
        else:
            await vp_task

    def _latest_price_map(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for sym in self.watchlist:
            if self.mode == MarketMode.LIVE and self.live_engines[sym].last_quote:
                out[sym] = self.live_engines[sym].last_quote.last_price
            else:
                out[sym] = from_cents(self.sim_engines[sym].last_price_cents)
        return out

    def _current_time_str(self, symbol: str) -> str:
        if self.mode == MarketMode.SIM and symbol in self.sim_engines:
            return self.sim_engines[symbol].sim_time_str
        return time.strftime("%H:%M:%S")

    def _settle_passive_fills(self, symbol: str, fills: list[tuple[str, float, int, str]]) -> list[OrderRecord]:
        updated_orders: list[OrderRecord] = []
        t_str = self._current_time_str(symbol)
        human_changed = False
        for oid, fill_p, fill_qty, role in fills:
            target_acct = self.account
            lookup_oid = oid
            if oid.startswith("BOT:"):
                parts = oid.split(":", 2)
                if len(parts) == 3 and parts[1] in self.arena.bots:
                    target_acct = self.arena.bots[parts[1]].account
                    lookup_oid = parts[2]
            order = target_acct.orders.get(lookup_oid)
            if order is None and not oid.startswith("BOT:"):
                for sub_acct in self.accounts.values():
                    if lookup_oid in sub_acct.orders:
                        target_acct = sub_acct
                        order = sub_acct.orders[lookup_oid]
                        break
            if not order or order.status not in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED):
                continue
            actual_qty = min(fill_qty, order.remaining_quantity)
            if actual_qty <= 0:
                continue
            sim_clk = self.sim_engines[symbol].sim_clock if (self.mode == MarketMode.SIM and symbol in self.sim_engines) else datetime.now(CST)
            target_acct.apply_fill(
                order,
                fill_p,
                actual_qty,
                role=role,
                time_str_override=t_str,
                sim_date=sim_clk.strftime("%Y-%m-%d"),
                sim_time=sim_clk.strftime("%Y-%m-%d %H:%M"),
            )
            if target_acct is self.account:
                human_changed = True
            order.queue_ahead = self.get_queue_ahead(symbol, oid)
            role_txt = "集合竞价" if role == "AUCTION" else "排队挂单"
            if order.remaining_quantity == 0:
                order.liquidity_note = f"{role_txt}已全部成交（均价 ¥{order.avg_fill_price:.2f}）"
            else:
                order.liquidity_note = (
                    f"{role_txt}部分成交 {order.filled_quantity // 100}/{order.quantity // 100}手，"
                    f"剩余 {order.remaining_quantity // 100}手继续排在队首"
                )
            updated_orders.append(order)
            if order.source.startswith("MODEL:"):
                self.account.log_model_action(
                    source=order.source,
                    action=f"{role}_FILL_{order.side.value}",
                    symbol=symbol,
                    detail=f"{role_txt}成交 {actual_qty // 100}手 @ ¥{fill_p:.2f}（累计 {order.filled_quantity}/{order.quantity}）",
                    status=order.status.value,
                    requested_qty=order.quantity,
                    filled_qty=order.filled_quantity,
                    slippage_bps=order.slippage_bps,
                )
        if human_changed:
            self._save_state()
        return updated_orders

    def _refresh_open_order_queues(self, symbol: str) -> None:
        for order in self.account.get_orders(active_only=True, symbol=symbol):
            order.queue_ahead = self.get_queue_ahead(symbol, order.order_id)

    def get_queue_ahead(self, symbol: str, order_id: str) -> int:
        if self.mode == MarketMode.LIVE:
            return self.live_engines[symbol].get_queue_ahead(order_id)
        return self.sim_engines[symbol].book.get_queue_ahead(order_id)

    async def _sim_loop(self) -> None:
        tick_count = 0
        while self._running:
            try:
                base_interval = 0.45
                sleep_sec = max(0.09, base_interval / max(0.25, self.speed))
                await asyncio.sleep(sleep_sec)

                if self.mode != MarketMode.SIM or self.paused:
                    continue

                tick_count += 1
                self.sim_ticks_processed += 1
                any_order_update = False

                # Correlated Multi-Factor Co-Movement (Live PCA Market + A-Share Seesaw + Sector Factors) + Contagion!
                live_mkt_bias = self._live_market_drift_bias if self.mirror_live_wind else 0.0
                z_factors, z_sectors = self._draw_correlated_factor_shocks(update_sim_indices=True)
                contagion_map = self.compute_sector_contagion_map()

                watched_syms = set(self._ws_callbacks.values()) | {self.active_symbol}
                # Exact phase-locked simulation clock increment: unwatched symbols stepped every 3rd tick
                # advance by `step_sec * acc_n` (exact integer seconds!) so ALL 26 stocks stay synchronized on
                # the same trading minute AND Brownian-bridge variance `sqrt(dt*n) * (sum Z / sqrt(n)) == sqrt(dt)*sum Z`
                # is preserved identically!
                step_sec = max(1, int(round(base_interval * min(2.5, self.speed) * 2.0)))
                for sym in list(self.watchlist):
                    # Always accumulate this tick's common factor draw so unwatched symbols stay phase-locked!
                    c_z_step, c_r2 = self._symbol_common_factor(sym, z_factors, z_sectors)
                    acc_z, acc_n = self._pending_factor_z.get(sym, (0.0, 0))
                    acc_z += c_z_step
                    acc_n += 1
                    if sym not in watched_syms and (tick_count % 3 != 0):
                        self._pending_factor_z[sym] = (acc_z, acc_n)
                        continue
                    self._pending_factor_z.pop(sym, None)
                    # Exact Brownian-bridge variance preservation across skipped ticks: Var(sum_n Z / sqrt(n)) == Var(Z)
                    eff_common_z = acc_z / math.sqrt(float(max(1, acc_n)))
                    eff_dt_sec = (step_sec * max(1, acc_n)) / 2.0

                    sim = self.sim_engines[sym]
                    sec_drift = live_mkt_bias
                    if self.mirror_live_wind:
                        sec_drift += self._sector_live_wind_for(sym)
                    if self.live_shadow_enabled:
                        sec_drift += self._live_shadow_pull_for(sym)
                    c_drift, c_att, c_leader = contagion_map.get(sym, (0.0, 0.0, ""))
                    passive_fills = sim.step(
                        dt_sec=eff_dt_sec,
                        sector_drift=sec_drift + c_drift,
                        sector_attention_boost=c_att,
                        contagion_leader=c_leader,
                        common_z=eff_common_z,
                        common_r2=c_r2,
                    )
                    if passive_fills:
                        self._settle_passive_fills(sym, passive_fills)
                        any_order_update = True
                    self._refresh_open_order_queues(sym)
                    if (
                        self.recorder.active
                        and self.recorder.active_source_mode == "SIM"
                        and (not self.recorder.active_symbols or sym in self.recorder.active_symbols)
                    ):
                        self.recorder.capture_frame(sim.snapshot(), list(sim.ticks)[:30])

                if await self.evaluate_algo_tasks():
                    any_order_update = True
                if self.alerts.rules:
                    for s in watched_syms:
                        if s in self.metas:
                            self.evaluate_alerts(s)

                await self._broadcast_state_frame(include_account=any_order_update or (tick_count % 3 == 0))
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(0.5)

    async def _live_poll_loop(self) -> None:
        while self._running:
            try:
                live_rec = self.recorder.active and self.recorder.active_source_mode == "LIVE"
                fast_poll = self.mode == MarketMode.LIVE or live_rec or self.live_shadow_enabled
                if fast_poll:
                    await asyncio.sleep(1.3)
                else:
                    # Responsive 0.5s sub-slices so starting LIVE recording wakes up immediately!
                    for _ in range(10):
                        await asyncio.sleep(0.5)
                        if not self._running or self.mode == MarketMode.LIVE or self.live_shadow_enabled or (
                            self.recorder.active and self.recorder.active_source_mode == "LIVE"
                        ):
                            break
                live_rec = self.recorder.active and self.recorder.active_source_mode == "LIVE"
                quotes = await self.feed.fetch_quotes_batch(self.watchlist + list(self.indices.keys()))
                if not quotes:
                    continue
                self._live_connected = True
                self._last_live_sync_ts = time.time()
                self._update_indices_from_quotes(quotes)
                any_fill = False
                now_ts = time.time()
                cn_status = get_cn_market_status()
                do_auto_cal = (
                    self._live_auto_cal_enabled
                    and cn_status == "LIVE_TRADING"
                    and (now_ts - self._last_live_cal_poll_ts) >= 20.0
                )
                cal_updated = 0
                for sym, q in quotes.items():
                    live = self.live_engines.get(sym)
                    if not live:
                        continue
                    maker_fills = live.on_quote(q)
                    if sym in self.sim_engines:
                        self.sim_engines[sym].backfill_live_valuation(
                            last_price=q.last_price,
                            pe_ttm=q.pe_ttm,
                            pb=q.pb,
                            market_cap_yi=q.market_cap_yi,
                            float_cap_yi=q.float_cap_yi,
                            volume_ratio=q.volume_ratio,
                        )
                    if live_rec and (not self.recorder.active_symbols or sym in self.recorder.active_symbols):
                        self.recorder.capture_frame(live.snapshot(), list(live.ticks)[:30])
                    if self.mode == MarketMode.LIVE:
                        if maker_fills:
                            wrapped = [(oid, fp, fq, "MAKER") for oid, fp, fq in maker_fills]
                            self._settle_passive_fills(sym, wrapped)
                            any_fill = True
                        self._refresh_open_order_queues(sym)
                    if do_auto_cal and sym in self.sim_engines:
                        has_act = self._symbol_has_user_activity(sym)
                        res_cal = self.sim_engines[sym].sync_live_microstructure(
                            live_quote=q,
                            sync_price=False,
                            has_user_activity=has_act,
                        )
                        if res_cal.get("book_valid_continuous"):
                            cal_updated += 1
                if do_auto_cal:
                    self._last_live_cal_poll_ts = now_ts
                    if cal_updated > 0:
                        self._last_live_cal_ts = now_ts
                        self._record_fidelity_point(self.get_live_calibration_report())
                if (
                    self.mirror_live_wind
                    and cn_status == "LIVE_TRADING"
                    and (now_ts - self._last_live_wind_poll_ts) >= 90.0
                ):
                    self._last_live_wind_poll_ts = now_ts
                    try:
                        await self.sync_live_market_wind_async(LiveWindSyncRequest(refresh_now=True))
                    except Exception:
                        pass
                # Every 4 minutes re-fit SIM volatility / fat-tail / clustering / jump parameters to today's
                # real minute bars (background task so the quote loop never stalls on HTTP).
                if (
                    self._live_auto_cal_enabled
                    and cn_status == "LIVE_TRADING"
                    and (now_ts - self._last_live_facts_poll_ts) >= 240.0
                    and (self._live_facts_task is None or self._live_facts_task.done())
                ):
                    self._last_live_facts_poll_ts = now_ts
                    self._live_facts_task = asyncio.create_task(
                        self.get_stylized_facts_async(symbols=list(self.watchlist), refresh_live=True)
                    )
                # Periodic Closed-Loop 6-Pillar Realism Drift Watchdog & Auto-Healer (non-blocking)
                if (
                    self._realism_auto_heal_enabled
                    and (now_ts - self._last_realism_check_ts) >= self._realism_watchdog_interval_sec
                    and (self._realism_watchdog_task is None or self._realism_watchdog_task.done())
                ):
                    self._last_realism_check_ts = now_ts
                    self._realism_watchdog_task = asyncio.create_task(
                        self.run_realism_watchdog_once_async()
                    )

                if self.mode == MarketMode.LIVE or any_fill:
                    await self._broadcast_state_frame(include_account=True)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(2.0)

    async def _demo_bot_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(2.4)
                if not self.arena.any_enabled() and not self.demo_bot_enabled:
                    continue
                if self.mode == MarketMode.SIM and self.paused:
                    continue
                if self.demo_bot_enabled and not self.arena.any_enabled():
                    self.arena.toggle("lob_mm", True)
                acted = await self.arena.step_all(self)
                if acted:
                    await self._broadcast_state_frame(include_account=True)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(2.0)

    # ---------- Multi-Strategy AI Bot Arena Real-Book Execution ----------

    async def place_arena_order(
        self,
        bot: StrategyBot,
        symbol: str,
        side: Side,
        order_type: OrderType,
        price: Optional[float],
        quantity: int,
        reason: str = "",
    ) -> OrderRecord:
        """Execute an Arena AI bot order directly against the SAME real finite-liquidity orderbook!"""
        orig_sym = normalize_symbol(symbol)
        sym = normalize_symbol(bot.focus_symbol if (bot.focus_symbol and bot.focus_symbol in self.metas and side == Side.BUY) else orig_sym)
        meta = self.metas[sym]
        snap = self.get_orderbook(sym)
        # If focus_symbol redirected a BUY to a different stock, re-anchor limit price to the actual target's ask1
        if sym != orig_sym and price is not None:
            price = snap.asks[0].price if snap.asks else snap.last_price

        t_str = self._current_time_str(sym)
        bench = (snap.asks[0].price if snap.asks else snap.last_price) if side == Side.BUY else (snap.bids[0].price if snap.bids else snap.last_price)
        min_buy_lot = 200 if meta.board == "STAR" else 100

        if side == Side.BUY:
            # Apply bot aggressiveness sizing & strict per-symbol max_position_pct guard (obeying STAR >=200 & A-share lots!)
            raw_scaled = int(round((quantity * max(0.3, float(bot.aggressiveness))) / 100.0)) * 100
            scaled_qty = max(min_buy_lot, raw_scaled)
            eq_now = max(10_000.0, bot.account.snapshot(self._latest_price_map()).total_equity)
            cur_pos = bot.account.positions.get(sym)
            cur_val = (cur_pos.total_qty * max(0.01, snap.last_price)) if cur_pos else 0.0
            max_val = eq_now * (max(10.0, min(95.0, float(bot.max_position_pct))) / 100.0)
            room_val = max(0.0, max_val - cur_val)
            max_add_qty = (int(room_val / max(0.01, snap.last_price)) // 100) * 100
            if max_add_qty < min_buy_lot:
                err_msg = f"已达单标的仓位上限 {bot.max_position_pct:.0f}%，风控拦截加仓"
                rec = bot.account.create_order_record(
                    sym, meta.name, side, order_type, price or bench, scaled_qty, 0.0,
                    bot.source_tag, reason, benchmark_price=bench, time_str_override=t_str,
                )
                bot.account.release_unfilled(rec, OrderStatus.REJECTED, err_msg)
                return rec
            quantity = max(min_buy_lot, min(scaled_qty, max_add_qty))
        else:
            # Ensure SELL obeys STAR (>=200 or full clearance if <200) and main-board odd-lot full clearance
            cur_pos = bot.account.positions.get(sym)
            avail = cur_pos.available_qty(bot.account.t_plus_1_enabled) if cur_pos else 0
            if meta.board == "STAR":
                if 0 < avail < 200:
                    quantity = avail
                elif avail >= 200:
                    quantity = min(avail, max(200, quantity))
            elif 0 < avail < 100:
                quantity = avail

        lim_c, freeze_p = self._resolve_order_prices(sym, side, order_type, price)
        disp_price = from_cents(lim_c) if lim_c is not None else freeze_p

        ok, err, frozen_cash = bot.account.validate_and_freeze_order(
            sym, meta.name, side, order_type, freeze_p, quantity, board=meta.board
        )
        if not ok:
            rec = bot.account.create_order_record(
                sym, meta.name, side, order_type, disp_price, quantity, 0.0,
                bot.source_tag, reason, benchmark_price=bench, time_str_override=t_str,
            )
            bot.account.release_unfilled(rec, OrderStatus.REJECTED, err)
            return rec

        order = bot.account.create_order_record(
            sym, meta.name, side, order_type, disp_price, quantity, frozen_cash,
            bot.source_tag, reason, benchmark_price=bench, time_str_override=t_str,
        )
        book_oid = f"BOT:{bot.bot_id}:{order.order_id}"

        if self.mode == MarketMode.LIVE:
            res = self.live_engines[sym].match_user_order(
                user_order_id=book_oid,
                side=side,
                order_type=order_type,
                limit_price_cents=lim_c,
                qty=quantity,
            )
        else:
            sim = self.sim_engines[sym]
            res = sim.book.match_order(
                side=side,
                order_type=order_type,
                limit_price_cents=lim_c,
                qty=quantity,
                owner="USER",
                user_order_id=book_oid,
                agent_type="MODEL",
            )
            if not res.rejected and res.filled_qty > 0:
                sim.record_user_trade_impact(side, res, is_ai_bot=True, ai_label=bot.name[:2])

        sim_clk_b = self.sim_engines[sym].sim_clock if sym in self.sim_engines else datetime.now(CST)
        for fill_ev in res.fills:
            bot.account.apply_fill(
                order,
                from_cents(fill_ev.price_cents),
                fill_ev.quantity,
                role="TAKER",
                time_str_override=t_str,
                sim_date=sim_clk_b.strftime("%Y-%m-%d"),
                sim_time=sim_clk_b.strftime("%Y-%m-%d %H:%M"),
            )

        if res.rejected:
            bot.account.release_unfilled(order, OrderStatus.REJECTED, res.reject_reason or "盘口拒单")
        elif res.resting_entry_id is not None:
            if res.resting_price_cents is not None:
                order.price = from_cents(res.resting_price_cents)
            order.status = OrderStatus.PARTIALLY_FILLED if order.filled_quantity > 0 else OrderStatus.OPEN
            order.queue_ahead = res.queue_ahead
            order.initial_queue_ahead = res.queue_ahead
            order.liquidity_note = res.liquidity_note or f"排队中（队前 {res.queue_ahead // 100}手）"
        elif res.cancelled_qty > 0 and order.filled_quantity == 0:
            bot.account.release_unfilled(order, OrderStatus.CANCELLED, res.liquidity_note or "盘口流动性不足未成交")
        elif res.cancelled_qty > 0:
            bot.account.release_unfilled(order, OrderStatus.CANCELLED, res.liquidity_note or "部分成交余量撤单")
        elif order.remaining_quantity == 0:
            order.status = OrderStatus.FILLED
            order.liquidity_note = res.liquidity_note or f"全部成交（均价 ¥{order.avg_fill_price:.2f}）"

        # Mirror into unified model activity log so user sees all AI arena competition live!
        fill_qty_lbl = (
            f"{order.filled_quantity}/{quantity}股"
            if (meta.board == "STAR" or quantity % 100 != 0 or order.filled_quantity % 100 != 0)
            else f"{order.filled_quantity // 100}/{quantity // 100}手"
        )
        self.account.log_model_action(
            source=bot.source_tag,
            action=f"PLACE_{side.value}",
            symbol=sym,
            detail=f"[{bot.name}] {reason} -> 成 {fill_qty_lbl} (滑点 {order.slippage_bps:+.1f}bp)",
            status=order.status.value,
            requested_qty=quantity,
            filled_qty=order.filled_quantity,
            slippage_bps=order.slippage_bps,
        )
        return order

    async def cancel_arena_order(self, bot: StrategyBot, order_id: str) -> None:
        order = bot.account.orders.get(order_id)
        if not order or order.status not in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED, OrderStatus.NEW):
            return
        sym = order.symbol
        book_oid = f"BOT:{bot.bot_id}:{order_id}"
        if self.mode == MarketMode.LIVE:
            self.live_engines[sym].cancel_user_order(book_oid)
        else:
            self.sim_engines[sym].book.cancel_user_order(book_oid)
        bot.account.release_unfilled(order, OrderStatus.CANCELLED, "策略自动撤超时挂单")

    def get_arena_status(self) -> ArenaStatusResponse:
        return self.arena.snapshot(self)

    def get_arena_history(self) -> ArenaHistoryResponse:
        return self.arena.get_history(self)

    async def toggle_arena_bot(self, bot_id: str, enabled: bool, symbol: Optional[str] = None) -> ArenaStatusResponse:
        if symbol:
            meta = await self.ensure_symbol(symbol)
            self.demo_bot_symbol = meta.symbol
        self.arena.toggle(bot_id, enabled)
        self.demo_bot_enabled = self.arena.any_enabled()
        await self._broadcast_state_frame(include_account=True)
        return self.arena.snapshot(self)

    async def configure_arena_bot(
        self,
        bot_id: str,
        aggressiveness: Optional[float] = None,
        max_position_pct: Optional[float] = None,
        focus_symbol: Optional[str] = None,
    ) -> ArenaStatusResponse:
        norm_focus: Optional[str] = None
        if focus_symbol is not None:
            if focus_symbol.strip():
                meta = await self.ensure_symbol(focus_symbol)
                norm_focus = meta.symbol
            else:
                norm_focus = ""
        self.arena.configure_bot(
            bot_id=bot_id,
            aggressiveness=aggressiveness,
            max_position_pct=max_position_pct,
            focus_symbol=norm_focus,
        )
        await self._broadcast_state_frame(include_account=True)
        return self.arena.snapshot(self)

    async def reset_arena(self, bot_id: Optional[str] = None) -> ArenaStatusResponse:
        # Cancel any resting arena orders in orderbook before resetting accounts
        targets = [self.arena.bots[bot_id]] if (bot_id and bot_id in self.arena.bots) else list(self.arena.bots.values())
        for b in targets:
            for o in list(b.account.get_orders(active_only=True)):
                await self.cancel_arena_order(b, o.order_id)
        self.arena.reset(bot_id)
        await self._broadcast_state_frame(include_account=True)
        return self.arena.snapshot(self)

    async def step_arena_once(self) -> ArenaStatusResponse:
        await self.arena.step_all(self, force=True)
        await self._broadcast_state_frame(include_account=True)
        return self.arena.snapshot(self)

    # ---------- Queries ----------

    def get_watchlist_summary(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for sym in self.watchlist:
            if sym not in self.metas:
                continue
            meta = self.metas[sym]
            if is_market_index_symbol(sym, meta.name):
                continue
            self._enrich_thematic_sector(sym)
            snap = self.get_orderbook(sym)
            sim = self.sim_engines.get(sym)
            c_stage = sim.kline_campaign.stage if sim else ""
            c_stage_cn = CAMPAIGN_STAGE_LABELS.get(c_stage, "") if c_stage else ""
            c_setup = (
                sim.kline_campaign.today_script.setup_cn
                if (sim and sim.kline_campaign.today_script.setup_type != "NONE")
                else ""
            )
            rows.append({
                "symbol": sym,
                "code": meta.code,
                "name": meta.name,
                "board": meta.board,
                "sector": meta.sector,
                "limit_pct": meta.limit_pct,
                "last_price": snap.last_price,
                "prev_close": snap.prev_close,
                "change": snap.change,
                "change_pct": snap.change_pct,
                "is_limit_up": snap.is_limit_up,
                "is_limit_down": snap.is_limit_down,
                "total_volume_lots": snap.total_volume_lots,
                "total_turnover": snap.total_turnover,
                "weibi_pct": snap.weibi_pct,
                "best_ask_lots": snap.asks[0].lots if snap.asks else 0,
                "best_bid_lots": snap.bids[0].lots if snap.bids else 0,
                "liquidity_profile": snap.liquidity_profile.value,
                "scenario": snap.scenario.value,
                "session_phase": snap.session_phase.value,
                "campaign_stage": c_stage,
                "campaign_stage_cn": c_stage_cn,
                "active_setup_cn": c_setup,
            })
        return rows

    def get_orderbook(self, symbol: str) -> OrderBookSnapshot:
        sym = normalize_symbol(symbol)
        if self.mode == MarketMode.LIVE:
            return self.live_engines[sym].snapshot()
        return self.sim_engines[sym].snapshot()

    def get_ticks(self, symbol: str, limit: int = 80) -> list[TickTrade]:
        sym = normalize_symbol(symbol)
        src = self.live_engines[sym].ticks if self.mode == MarketMode.LIVE else self.sim_engines[sym].ticks
        return list(src)[:limit]

    def get_intraday(self, symbol: str) -> list[IntradayPoint]:
        sym = normalize_symbol(symbol)
        if self.mode == MarketMode.LIVE and self.live_engines[sym].intraday:
            return self.live_engines[sym].intraday
        return self.sim_engines[sym].intraday

    async def get_intraday_5d_async(self, symbol: str) -> dict:
        """
        Authentic 同花顺 五日分时 (5-Day Continuous Intraday Curve):
        Combines the prior 4 trading sessions of 5-minute exchange bars (or deterministic 5-minute paths
        for multi-day simulated `切次日` sessions) with today's live intraday curve, computing per-day
        running VWAP (`avg_price`) and exact 5-day reference baseline (`prev_close` before Day 1).
        """
        import hashlib

        meta = await self.ensure_symbol(symbol)
        sym = meta.symbol
        bars_5m, bars_1d = await asyncio.gather(
            self.get_klines_async(sym, period="5m"),
            self.get_klines_async(sym, period="1d"),
        )

        # Standard A-share 48 five-minute slots per session (09:35..11:30, 13:05..15:00)
        slot_times: list[str] = []
        for h, m_start, m_end in ((9, 35, 55), (10, 0, 55), (11, 0, 30), (13, 5, 55), (14, 0, 55), (15, 0, 0)):
            m = m_start
            while m <= m_end:
                slot_times.append(f"{h:02d}:{m:02d}")
                m += 5

        def _synth_day_from_kline(bar: KlineBar) -> list[dict]:
            d_str = bar.time[:10]
            seed_val = int(hashlib.md5(f"{sym}:{d_str}".encode("utf-8")).hexdigest()[:8], 16)
            rng = random.Random(seed_val)
            op, hi, lo, cl = float(bar.open), float(bar.high), float(bar.low), float(bar.close)
            hi_idx = rng.randint(5, 28) if cl >= op else rng.randint(2, 16)
            lo_idx = rng.randint(2, 16) if cl >= op else rng.randint(20, 44)
            if hi_idx == lo_idx:
                lo_idx = max(1, min(46, hi_idx + 8))
            waypoints = sorted([(0, op), (hi_idx, hi), (lo_idx, lo), (47, cl)], key=lambda x: x[0])
            total_v = max(48, int(bar.volume_lots or 480))
            pts: list[dict] = []
            cum_v = 0.0
            cum_val = 0.0
            for idx, tm in enumerate(slot_times):
                # Piecewise linear + tiny Brownian bridge jitter clamped to [lo, hi]
                px = cl
                for w_i in range(len(waypoints) - 1):
                    x0, y0 = waypoints[w_i]
                    x1, y1 = waypoints[w_i + 1]
                    if x0 <= idx <= x1:
                        frac = 0.0 if x1 == x0 else (idx - x0) / float(x1 - x0)
                        base = y0 + (y1 - y0) * frac
                        if idx not in (0, hi_idx, lo_idx, 47):
                            base += rng.gauss(0.0, max(0.005, (hi - lo) * 0.06))
                        px = max(lo, min(hi, round_price(base)))
                        break
                # U-shaped intraday volume weight (busier at open & close)
                u_w = 1.65 if idx < 4 else (1.45 if idx >= 43 else (0.72 if 18 <= idx <= 28 else 1.0))
                v_lot = max(1, int(round((total_v / 48.0) * u_w * rng.uniform(0.7, 1.3))))
                cum_v += v_lot
                cum_val += px * v_lot
                avg_p = round_price(cum_val / max(1.0, cum_v))
                pts.append({"date": d_str, "time": tm, "price": px, "avg_price": avg_p, "volume_lots": v_lot})
            return pts

        # 1. Group real 5m exchange bars by date
        by_day: dict[str, list[dict]] = {}
        for b in bars_5m:
            d_str = b.time[:10]
            hhmm = b.time[11:16] if len(b.time) >= 16 else "15:00"
            if d_str not in by_day:
                by_day[d_str] = []
            by_day[d_str].append(
                {
                    "date": d_str,
                    "time": hhmm,
                    "price": float(b.close),
                    "avg_price": float(b.close),
                    "volume_lots": max(0, int(b.volume_lots)),
                }
            )

        # Compute authentic per-day running VWAP on real 5m sessions
        for d_str, lst in by_day.items():
            lst.sort(key=lambda x: x["time"])
            cv = 0.0
            cval = 0.0
            for idx, pt in enumerate(lst):
                v = float(pt["volume_lots"])
                if v > 0:
                    cv += v
                    cval += pt["price"] * v
                    pt["avg_price"] = round_price(cval / cv)
                elif idx > 0:
                    pt["avg_price"] = round_price((lst[idx - 1]["avg_price"] * idx + pt["price"]) / (idx + 1))

        # 2. Fold in any multi-day simulated daily bars (from `切次日` / `+5日`) so 5D curve advances across simulated days!
        today_str = ""
        if self.mode == MarketMode.SIM:
            sim = self.sim_engines[sym]
            today_str = sim.sim_clock.strftime("%Y-%m-%d")
            for sb in sim._sim_daily_bars:
                sd = sb.time[:10]
                if sd != today_str and sd not in by_day:
                    by_day[sd] = _synth_day_from_kline(sb)
        else:
            if by_day:
                today_str = max(by_day.keys())
            elif bars_1d:
                today_str = bars_1d[-1].time[:10]

        # Ensure historical daily bars fill up to 4 prior days even if 5m cache is sparse/offline
        if len(by_day) < 5 and bars_1d:
            for db in bars_1d[-8:]:
                dd = db.time[:10]
                if dd != today_str and dd not in by_day:
                    by_day[dd] = _synth_day_from_kline(db)

        # 3. Build today's live rightmost session column from active intraday stream (buckets cleanly to <= 48 5m points)
        live_pts = self.get_intraday(sym)
        if today_str and live_pts:
            # Downsample 1-minute live intraday stream to crisp 5-minute buckets while always keeping latest tick!
            buckets: dict[str, dict] = {}
            for pt in live_pts:
                tm = pt.time_str[:5]
                try:
                    hh, mm = int(tm[:2]), int(tm[3:5])
                    b_mm = ((mm + 4) // 5) * 5
                    if b_mm >= 60:
                        hh += 1
                        b_mm = 0
                    key = f"{hh:02d}:{b_mm:02d}"
                except Exception:
                    key = tm
                prev_b = buckets.get(key)
                if prev_b is None:
                    buckets[key] = {
                        "date": today_str,
                        "time": tm,
                        "price": float(pt.price),
                        "avg_price": float(pt.avg_price or pt.price),
                        "volume_lots": max(0, int(pt.volume_lots)),
                    }
                else:
                    prev_b["time"] = tm
                    prev_b["price"] = float(pt.price)
                    prev_b["avg_price"] = float(pt.avg_price or pt.price)
                    prev_b["volume_lots"] += max(0, int(pt.volume_lots))
            by_day[today_str] = [buckets[k] for k in sorted(buckets.keys())]

        all_days = sorted(by_day.keys())
        if today_str and today_str in all_days:
            prior_days = [d for d in all_days if d < today_str][-4:]
            day_dates = prior_days + [today_str]
        else:
            day_dates = all_days[-5:]

        # 4. Exact 5-day baseline prev_close (daily close strictly before day_dates[0])
        base_prev_close = meta.prev_close
        if day_dates and bars_1d:
            first_d = day_dates[0]
            prior_daily = [b for b in bars_1d if b.time[:10] < first_d]
            if prior_daily:
                base_prev_close = float(prior_daily[-1].close)
            elif by_day.get(first_d):
                base_prev_close = float(by_day[first_d][0]["price"])
        elif day_dates and by_day.get(day_dates[0]):
            base_prev_close = float(by_day[day_dates[0]][0]["price"])

        points_out: list[dict] = []
        for d_idx, d_str in enumerate(day_dates):
            for pt in by_day.get(d_str, []):
                points_out.append({**pt, "day_index": d_idx})

        return {
            "symbol": sym,
            "mode": self.mode.value,
            "prev_close": round_price(base_prev_close),
            "limit_up": meta.limit_up,
            "limit_down": meta.limit_down,
            "days": day_dates,
            "points": points_out,
        }

    async def get_klines_async(self, symbol: str, period: str = "1d") -> list[KlineBar]:
        """Return full multi-year / multi-hundred-bar K-lines for all 11 periods, merging live/SIM latest tick."""
        sym = normalize_symbol(symbol)
        now = time.time()
        cache_key = (sym, period)
        cached = self._kline_cache.get(cache_key)
        ttl = 30.0 if period in ("1m", "5m", "15m", "30m") else 180.0
        bars: list[KlineBar] = []
        if cached and (now - cached[0]) < ttl:
            bars = [b.model_copy() for b in cached[1]]
        else:
            fetched = await self.feed.fetch_klines(sym, period=period)
            if fetched:
                self._kline_cache[cache_key] = (now, fetched)
                bars = [b.model_copy() for b in fetched]
            else:
                bars = [b.model_copy() for b in self.get_klines(sym, period=period)]

        # Merge live/SIM latest price & newly rolled SIM session bars WITHOUT ever corrupting closed 15:00 historical bars!
        if bars:
            snap = self.get_orderbook(sym)
            lp = snap.last_price
            if self.mode == MarketMode.SIM and period in ("1m", "5m", "15m", "30m", "60m", "120m"):
                sim = self.sim_engines[sym]
                sim_bars = sim.get_sim_session_klines(period=period)
                last_t = bars[-1].time
                appended = 0
                for sb in sim_bars:
                    if sb.time > last_t:
                        bars.append(sb.model_copy())
                        last_t = sb.time
                        appended += 1
                    elif sb.time == last_t and appended > 0:
                        bars[-1] = sb.model_copy()
                # If SIM clock was manually jumped earlier than last historical bar (e.g. jump_session 09:15),
                # append a clean live bar for the current SIM session instead of warping historical 15:00 close!
                if appended == 0 and sim_bars:
                    live_tail = sim_bars[-1].model_copy()
                    if live_tail.time <= last_t:
                        live_tail.time = f"SIM {sim.sim_clock.strftime('%H:%M')}"
                    bars.append(live_tail)
            elif self.mode == MarketMode.SIM and period == "1d":
                # Preserve every simulated trading day (切次日 D2/D3/D4...) as its own distinct daily candle!
                # Previously all future SIM days were smeared onto the single last historical candle causing overlapping/distorted bars.
                sim = self.sim_engines[sym]
                hist_tail_date = bars[-1].time[:10]
                sim_days: list[KlineBar] = list(sim._sim_daily_bars)
                # Also pick up any newer days in sim.klines_1d not yet in _sim_daily_bars
                seen_dates = {b.time[:10] for b in sim_days}
                for kb in sim.klines_1d:
                    d_str = kb.time[:10]
                    if d_str > hist_tail_date and d_str not in seen_dates:
                        sim_days.append(kb)
                        seen_dates.add(d_str)
                sim_days.sort(key=lambda b: b.time[:10])

                for sb in sim_days:
                    sd = sb.time[:10]
                    if sd > bars[-1].time[:10]:
                        bars.append(sb.model_copy())
                    elif sd == bars[-1].time[:10]:
                        bars[-1] = sb.model_copy()

                cur_day_str = sim.sim_clock.strftime("%Y-%m-%d")
                if lp > 0:
                    cur_op = snap.open_price if snap.open_price > 0 else lp
                    cur_hi = max(cur_op, snap.high_price if snap.high_price > 0 else lp, lp)
                    cur_lo = min(cur_op, snap.low_price if snap.low_price > 0 else lp, lp)
                    from backend.engine.kline_campaign import bar_event_marker

                    live_bo = (
                        "LIMIT_UP_SEALED" if snap.is_limit_up
                        else ("LIMIT_DOWN" if snap.is_limit_down
                        else ("BROKEN_BOARD" if sim.broken_board_count > 0 else "NORMAL"))
                    )
                    live_ev_tag, live_ev_det = bar_event_marker(
                        sim.kline_campaign.today_script,
                        sim.kline_campaign.stage,
                        board_outcome=live_bo,
                    )
                    # Only display live intraday tag once day is underway or setup/board outcome is notable
                    if live_bo == "NORMAL" and sim.kline_campaign.today_script.setup_type == "NONE" and not sim.kline_campaign.closing_defense_triggered:
                        live_ev_tag, live_ev_det = None, None
                    if cur_day_str > bars[-1].time[:10]:
                        bars.append(
                            KlineBar(
                                time=cur_day_str,
                                open=cur_op,
                                high=cur_hi,
                                low=cur_lo,
                                close=lp,
                                volume_lots=snap.total_volume_lots,
                                turnover=snap.total_turnover,
                                event_tag=live_ev_tag,
                                event_detail=live_ev_det,
                            )
                        )
                    elif cur_day_str == bars[-1].time[:10]:
                        tail = bars[-1]
                        if cur_day_str > hist_tail_date:
                            # Pure simulated future day: use exact simulated day's OHLCV without leaking historical day's range!
                            tail.open = cur_op
                            tail.high = cur_hi
                            tail.low = cur_lo
                            tail.close = lp
                            tail.volume_lots = max(tail.volume_lots, snap.total_volume_lots)
                            tail.turnover = max(tail.turnover, snap.total_turnover)
                            if live_ev_tag:
                                tail.event_tag = live_ev_tag
                                tail.event_detail = live_ev_det
                        else:
                            tail.close = lp
                            tail.high = max(tail.high, cur_hi)
                            tail.low = min(tail.low, cur_lo)
                            if snap.total_volume_lots > 0:
                                tail.volume_lots = max(tail.volume_lots, snap.total_volume_lots)
                                tail.turnover = max(tail.turnover, snap.total_turnover)
                            if live_ev_tag:
                                tail.event_tag = live_ev_tag
                                tail.event_detail = live_ev_det
            elif self.mode == MarketMode.SIM and period in ("1w", "1M", "1q", "1y") and sym in self.sim_engines:
                # Roll future simulated days cleanly into higher-timeframe candles by calendar bucket (week/month/quarter/year)
                sim = self.sim_engines[sym]
                sim_days = sorted(sim._sim_daily_bars, key=lambda b: b.time[:10])
                from datetime import datetime as _dt

                def _bucket_key(d_str: str) -> str:
                    try:
                        d_obj = _dt.strptime(d_str[:10], "%Y-%m-%d").date()
                    except Exception:
                        return d_str[:10]
                    if period == "1w":
                        iso = d_obj.isocalendar()
                        return f"{iso[0]}-W{iso[1]:02d}"
                    if period == "1M":
                        return f"{d_obj.year}-{d_obj.month:02d}"
                    if period == "1q":
                        return f"{d_obj.year}-Q{(d_obj.month - 1) // 3 + 1}"
                    return f"{d_obj.year}"

                last_hist_d = bars[-1].time[:10]
                last_bkey = _bucket_key(last_hist_d)
                for sb in sim_days:
                    sd = sb.time[:10]
                    if sd <= last_hist_d:
                        continue
                    bk = _bucket_key(sd)
                    if bk == last_bkey:
                        tail = bars[-1]
                        tail.high = max(tail.high, sb.high)
                        tail.low = min(tail.low, sb.low)
                        tail.close = sb.close
                        tail.volume_lots += sb.volume_lots
                        tail.turnover = round(tail.turnover + sb.turnover, 2)
                    else:
                        bars.append(sb.model_copy())
                        last_bkey = bk
                if lp > 0 and not sim_days:
                    tail = bars[-1]
                    tail.close = lp
                    tail.high = max(tail.high, lp)
                    tail.low = min(tail.low, lp)
            elif lp > 0:
                tail = bars[-1]
                tail.close = lp
                tail.high = max(tail.high, lp)
                tail.low = min(tail.low, lp)
                if period == "1d" and snap.total_volume_lots > 0:
                    tail.high = max(tail.high, snap.high_price)
                    tail.low = min(tail.low, snap.low_price)
                    tail.volume_lots = max(tail.volume_lots, snap.total_volume_lots)
                    tail.turnover = max(tail.turnover, snap.total_turnover)
        return bars

    def get_klines(self, symbol: str, period: str = "1d") -> list[KlineBar]:
        sym = normalize_symbol(symbol)
        if self.mode == MarketMode.LIVE:
            live = self.live_engines[sym]
            if period == "1d" and live.klines_1d:
                return live.klines_1d
            if period == "5m" and live.klines_5m:
                return live.klines_5m
            if period == "15m" and live.klines_15m:
                return live.klines_15m
        sim = self.sim_engines[sym]
        if period == "1m":
            return sim.klines_1m
        if period == "5m":
            return sim.klines_5m
        if period == "15m":
            return sim.klines_15m
        return sim.klines_1d

    def get_account_snapshot(self) -> AccountSnapshot:
        return self.account.snapshot(self._latest_price_map())

    def get_account_tca(self) -> AccountTcaResponse:
        return compute_account_tca(self.account)

    def get_trading_journal(self) -> TradingJournalResponse:
        return compute_trading_journal(self.account)

    def _summarize_sub_account(self, aid: str, acct: TradingAccount, price_map: dict[str, float]) -> SubAccountSummary:
        snap = acct.snapshot(price_map)
        return SubAccountSummary(
            account_id=aid,
            label=self.account_labels.get(aid, aid),
            is_active=(aid == self.active_account_id),
            initial_cash=snap.initial_cash,
            available_cash=snap.available_cash,
            market_value=snap.market_value,
            total_equity=snap.total_equity,
            total_pnl=snap.total_pnl,
            total_pnl_pct=snap.total_pnl_pct,
            realized_pnl=snap.realized_pnl,
            win_rate_pct=snap.win_rate_pct,
            max_drawdown_pct=snap.max_drawdown_pct,
            trade_count=snap.trade_count,
            positions_count=len(snap.positions),
            margin_debt=acct.margin_debt,
            trading_day=snap.trading_day,
        )

    def list_sub_accounts(self, sort_by_pnl: bool = False) -> SubAccountsListResponse:
        pm = self._latest_price_map()
        rows = [self._summarize_sub_account(aid, acct, pm) for aid, acct in self.accounts.items()]
        if sort_by_pnl:
            rows.sort(key=lambda r: (r.total_pnl_pct, r.total_equity), reverse=True)
        return SubAccountsListResponse(active_account_id=self.active_account_id, accounts=rows)

    async def create_sub_account(self, req: CreateSubAccountRequest) -> SubAccountSummary:
        aid = req.account_id.strip()
        if aid in self.accounts:
            raise ValueError(f"子账户已存在: {aid}")
        acct = TradingAccount(initial_cash=req.initial_cash)
        acct.t_plus_1_enabled = req.t_plus_1_enabled
        if req.margin_enabled:
            acct.configure_margin(enabled=True, max_leverage=req.max_leverage)
        self.accounts[aid] = acct
        self.account_labels[aid] = req.label.strip() or aid
        self._save_state(force=True)
        return self._summarize_sub_account(aid, acct, self._latest_price_map())

    async def activate_sub_account(self, account_id: str) -> SubAccountsListResponse:
        aid = account_id.strip()
        if aid not in self.accounts:
            raise KeyError(f"未找到子账户: {aid}")
        self.active_account_id = aid
        self.account = self.accounts[aid]
        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)
        return self.list_sub_accounts()

    async def delete_sub_account(self, account_id: str) -> dict[str, Any]:
        aid = account_id.strip()
        if aid == "default":
            raise ValueError("默认主账户 default 不可删除")
        if aid == self.active_account_id:
            raise ValueError("当前激活的子账户不可删除，请先切换至其他账户")
        if aid not in self.accounts:
            raise KeyError(f"未找到子账户: {aid}")
        self.accounts.pop(aid)
        self.account_labels.pop(aid, None)
        if self.sub_accounts_dir is not None:
            f = self.sub_accounts_dir / f"{aid}.json"
            if f.exists():
                try:
                    f.unlink()
                except Exception:
                    pass
        self._save_state(force=True)
        return {"deleted": aid, "active_account_id": self.active_account_id, "accounts_count": len(self.accounts)}

    async def analyze_pairs_async(self, req: PairsAnalyzeRequest) -> PairsAnalyzeResponse:
        meta_a, meta_b = await asyncio.gather(
            self.ensure_symbol(req.symbol_a),
            self.ensure_symbol(req.symbol_b),
        )
        if meta_a.symbol == meta_b.symbol:
            raise ValueError("配对分析需要两个不同的标的")
        bars_a, bars_b = await asyncio.gather(
            self.get_klines_async(meta_a.symbol, period="1d"),
            self.get_klines_async(meta_b.symbol, period="1d"),
        )
        snap_a = self.get_orderbook(meta_a.symbol)
        snap_b = self.get_orderbook(meta_b.symbol)
        return compute_pairs_analysis(
            meta_a=meta_a,
            bars_a=bars_a,
            price_a=snap_a.last_price,
            meta_b=meta_b,
            bars_b=bars_b,
            price_b=snap_b.last_price,
            req=req,
        )

    async def get_correlation_matrix_async(self, req: CorrelationMatrixRequest) -> CorrelationMatrixResponse:
        """Compute cross-sectional Pearson correlation matrix, annualized vol, Beta vs CSI 300 & Sharpe across symbols."""
        raw_list = req.symbols if req.symbols else [s for s in self.watchlist if not is_market_index_symbol(s)][:8]
        norm_syms: list[str] = []
        for raw in raw_list[:15]:
            meta = await self.ensure_symbol(raw)
            if not req.symbols and is_market_index_symbol(meta.symbol, meta.name):
                continue
            if meta.symbol not in norm_syms:
                norm_syms.append(meta.symbol)
        tasks = [self.get_klines_async(s, period="1d") for s in norm_syms]
        tasks.append(self.feed.fetch_klines("sh000300", period="1d", count=max(90, req.lookback_days + 20)))
        res_all = await asyncio.gather(*tasks)
        bars_map = {s: b for s, b in zip(norm_syms, res_all[:-1])}
        csi300_bars = res_all[-1]
        return compute_correlation_matrix(
            metas=self.metas,
            bars_by_symbol=bars_map,
            csi300_bars=csi300_bars,
            lookback_days=req.lookback_days,
        )

    async def optimize_portfolio_async(self, req: Any):
        """Run Markowitz / Ledoit-Wolf / Risk-Parity (ERC) / Max-Diversification Portfolio Optimization."""
        raw_list = req.symbols if req.symbols else self.watchlist[:6]
        norm_syms: list[str] = []
        for raw in raw_list[:15]:
            meta = await self.ensure_symbol(raw)
            if meta.symbol not in norm_syms:
                norm_syms.append(meta.symbol)
        bar_lists = await asyncio.gather(*(self.get_klines_async(s, period="1d") for s in norm_syms))
        bars_map = {s: b for s, b in zip(norm_syms, bar_lists)}
        return optimize_portfolio(metas=self.metas, bars_by_symbol=bars_map, req=req)

    async def get_rrg_rotation_async(self, req: Any):
        """Compute JdK Relative Rotation Graph (RS-Ratio & RS-Momentum 4-Quadrant Rotation) vs benchmark."""
        raw_list = req.symbols if req.symbols else [s for s in self.watchlist if not is_market_index_symbol(s)][:8]
        norm_syms: list[str] = []
        for raw in raw_list[:15]:
            meta = await self.ensure_symbol(raw)
            if not req.symbols and is_market_index_symbol(meta.symbol, meta.name):
                continue
            if meta.symbol not in norm_syms:
                norm_syms.append(meta.symbol)
        bench = normalize_symbol(req.benchmark or "sh000300")
        tasks = [self.get_klines_async(s, period="1d") for s in norm_syms]
        tasks.append(self.feed.fetch_klines(bench, period="1d", count=max(90, req.lookback_days + 25)))
        res_all = await asyncio.gather(*tasks)
        bars_map = {s: b for s, b in zip(norm_syms, res_all[:-1])}
        bench_bars = list(res_all[-1] or [])
        if len(bench_bars) < 25:
            # Resilient fallback when upstream index K-line feed transiently hiccups: build an equal-weighted
            # composite benchmark across the requested stocks' daily bars so RRG stays 100% available!
            by_date: dict[str, list[float]] = {}
            for bl in bars_map.values():
                if not bl or bl[0].close <= 0:
                    continue
                base_c = float(bl[0].close)
                for b in bl:
                    if b.close > 0:
                        by_date.setdefault(str(b.time), []).append((float(b.close) / base_c) * 3500.0)
            bench_bars = [
                KlineBar(
                    time=d,
                    open=round(sum(vs) / len(vs), 2),
                    high=round(sum(vs) / len(vs), 2),
                    low=round(sum(vs) / len(vs), 2),
                    close=round(sum(vs) / len(vs), 2),
                    volume_lots=100_000,
                )
                for d, vs in sorted(by_date.items())
                if vs
            ]
        return compute_rrg_rotation(self.metas, bars_map, bench_bars, req.model_copy(update={"benchmark": bench}))

    async def get_alpha_leaderboard_async(self, req: Any):
        """Run cross-sectional Z-scored multi-factor Alpha ranking across stock universe."""
        raw_list = req.symbols if req.symbols else [s for s in self.watchlist if not is_market_index_symbol(s)]
        norm_syms: list[str] = []
        for raw in raw_list[:20]:
            meta = await self.ensure_symbol(raw)
            if not req.symbols and is_market_index_symbol(meta.symbol, meta.name):
                continue
            if meta.symbol not in norm_syms:
                norm_syms.append(meta.symbol)
        bar_lists = await asyncio.gather(*(self.get_klines_async(s, period="1d") for s in norm_syms))
        factors_map: dict[str, Any] = {}
        ms_map: dict[str, Any] = {}
        for s, bl in zip(norm_syms, bar_lists):
            snap = self.get_orderbook(s)
            ms = self.get_microstructure_analytics(s)
            ms_map[s] = ms
            factors_map[s] = compute_quant_factors(meta=self.metas[s], bars=bl, snap=snap, ms=ms)
        return compute_alpha_leaderboard(self.metas, factors_map, ms_map, req)

    async def rebalance_portfolio_async(self, req: RebalanceRequest) -> RebalanceResponse:
        """
        Institutional Target-Weight Portfolio Rebalancer:
        Supports EQUAL_WEIGHT, INVERSE_VOL (Risk-Parity), ALPHA_SCORE, and CUSTOM target weights.
        Computes A-share lot-rounded diffs, orders SELL legs before BUY legs, obeys T+1, and supports dry_run or live execution.
        """
        norm_custom: dict[str, float] = {}
        for k, v in (req.target_weights or {}).items():
            meta = await self.ensure_symbol(k)
            norm_custom[meta.symbol] = float(v)

        norm_targets: list[str] = []
        source_syms = list(req.symbols) if req.symbols else (list(norm_custom.keys()) if norm_custom else [p.symbol for p in self.account.positions.values() if p.total_qty > 0])
        for raw in source_syms:
            meta = await self.ensure_symbol(raw)
            if meta.symbol not in norm_targets:
                norm_targets.append(meta.symbol)
        if not norm_targets:
            raise ValueError("调仓目标标的不能为空，请传入 symbols 或 target_weights")

        effective_mode = (
            "CUSTOM"
            if (norm_custom and req.weighting_mode == "EQUAL_WEIGHT")
            else req.weighting_mode
        )
        bars_map: dict[str, list[KlineBar]] = {}
        alpha_scores: dict[str, float] = {}
        if effective_mode in ("INVERSE_VOL", "ALPHA_SCORE"):
            bar_lists = await asyncio.gather(*(self.get_klines_async(s, period="1d") for s in norm_targets))
            bars_map = {s: b for s, b in zip(norm_targets, bar_lists)}
            if effective_mode == "ALPHA_SCORE":
                for s in norm_targets:
                    fac = compute_quant_factors(
                        meta=self.metas[s],
                        bars=bars_map[s],
                        snap=self.get_orderbook(s),
                        ms=self.get_microstructure_analytics(s),
                    )
                    alpha_scores[s] = fac.composite_alpha_score

        acct_snap = self.get_account_snapshot()
        all_need_obs = set(norm_targets) | {p.symbol for p in acct_snap.positions if p.total_qty > 0}
        obs = {s: self.get_orderbook(s) for s in all_need_obs if s in self.metas}

        tgt_w_pct, legs, tot_sell, tot_buy = compute_rebalance_plan(
            account_snap=acct_snap,
            metas=self.metas,
            orderbooks=obs,
            bars_by_symbol=bars_map,
            alpha_scores=alpha_scores,
            req=req,
            normalized_targets=norm_targets,
            normalized_custom_weights=norm_custom,
        )

        if req.dry_run:
            return RebalanceResponse(
                weighting_mode=effective_mode,
                dry_run=True,
                equity_before_rmb=acct_snap.total_equity,
                cash_reserve_pct=req.cash_reserve_pct,
                target_weights_pct=tgt_w_pct,
                total_sell_rmb=tot_sell,
                total_buy_rmb=tot_buy,
                executed_legs=0,
                legs=legs,
            )

        # Execute SELL legs first, then BUY legs through real finite-liquidity matching engine!
        exec_count = 0
        for leg in legs:
            if leg.action == "HOLD" or leg.planned_quantity <= 0:
                continue
            side = Side.SELL if leg.action == "SELL" else Side.BUY
            ord_rec = await self.place_order(
                PlaceOrderRequest(
                    symbol=leg.symbol,
                    side=side,
                    order_type=req.order_type,
                    quantity=leg.planned_quantity,
                    source=req.source or "REBALANCE",
                    reason=f"组合再平衡({effective_mode}) 权重 {leg.current_weight_pct:.1f}%→{leg.target_weight_pct:.1f}%",
                )
            )
            leg.order_id = ord_rec.order_id
            leg.executed_quantity = ord_rec.filled_quantity
            leg.avg_fill_price = ord_rec.avg_fill_price
            if ord_rec.status == OrderStatus.REJECTED:
                leg.status = "REJECTED"
                leg.message = ord_rec.reject_reason or "再平衡子单被拒"
            else:
                leg.status = "EXECUTED"
                leg.message = f"已执行 {ord_rec.filled_quantity}/{leg.planned_quantity}股 @ 均价 ¥{ord_rec.avg_fill_price:.2f}"
                exec_count += 1

        self.hub.emit(
            "PORTFOLIO_REBALANCED",
            f"组合再平衡({effective_mode})执行完成：成功提交 {exec_count} 笔调仓单（卖 ¥{tot_sell:,.0f} / 买 ¥{tot_buy:,.0f}）",
            source=req.source or "REBALANCE",
            payload={"weighting_mode": effective_mode, "executed_legs": exec_count, "target_weights_pct": tgt_w_pct},
        )
        return RebalanceResponse(
            weighting_mode=effective_mode,
            dry_run=False,
            equity_before_rmb=acct_snap.total_equity,
            cash_reserve_pct=req.cash_reserve_pct,
            target_weights_pct=tgt_w_pct,
            total_sell_rmb=tot_sell,
            total_buy_rmb=tot_buy,
            executed_legs=exec_count,
            legs=legs,
        )

    def get_margin_status(self):
        return self.account.get_margin_status(self._latest_price_map())

    def get_compliance_report(self):
        return build_compliance_report(
            account=self.account,
            snapshot=self.get_account_snapshot(),
            hub=self.hub,
            stp_events_count=self.stp_events_count,
            account_id=self.active_account_id,
        )

    def get_fills_csv(self) -> str:
        return export_fills_csv(self.account)

    def get_journal_csv(self) -> str:
        return export_journal_csv(self.get_trading_journal())

    def get_cashflows_csv(self) -> str:
        return export_cashflows_csv(self.account)

    def get_audit_csv(self, limit: int = 500) -> str:
        evs = self.hub.list_audit_events(limit=limit) if self.hub is not None else []
        return export_audit_csv(evs)

    async def get_corporate_calendar_async(self, symbol: str):
        meta = await self.ensure_symbol(symbol)
        now = time.time()
        cached = self._calendar_cache.get(meta.symbol)
        if cached and (now - cached[0]) < 1800.0:
            return cached[1]
        res = await self.feed.fetch_corporate_calendar(meta.symbol, name=meta.name)
        if res.events:
            self._calendar_cache[meta.symbol] = (now, res)
        return res

    async def get_ths_hot_rank_async(self, limit: int = 50):
        """Fetch and cache real live TongHuaShun (同花顺) Popularity Hot Rank Top 100."""
        now = time.time()
        if self._hot_rank_cache[1] is not None and (now - self._hot_rank_cache[0]) < 90.0:
            res = self._hot_rank_cache[1]
            return res.model_copy(update={"items": res.items[:limit]})
        fresh = await self.feed.fetch_ths_hot_rank(limit=100)
        if fresh.items or self._hot_rank_cache[1] is None:
            self._hot_rank_cache = (now, fresh)
        res = self._hot_rank_cache[1] or fresh
        # Enrich watchlist StockMeta.concept_tags from real TongHuaShun hot-rank concepts
        for it in res.items:
            m = self.metas.get(it.symbol)
            if m and it.concept_tags:
                merged = list(dict.fromkeys(list(m.concept_tags) + list(it.concept_tags)))
                m.concept_tags = merged[:8]
        return res.model_copy(update={"items": res.items[:limit]})

    def compute_sector_contagion_map(self) -> dict[str, tuple[float, float, str]]:
        """
        Real-time A-share Sector/Concept Leader Contagion Engine (板块龙头共振与概念溢出):
        - When a leader stock surges (+3%+ / high attention / limit-up sealed), same-sector and shared-concept
          peers receive upward price drift + visibility attention boost ("龙头封板 -> 小弟跟风被看见补涨").
        - When a leader suffers a broken-board waterfall (BIG_NOODLE_DUMP) or plunges <= -4.5%, peers feel negative drag.
        Returns {peer_symbol: (drift_boost, attention_boost, leader_name)}.
        """
        generic_tags = {
            "融资融券", "沪股通", "深股通", "MSCI", "MSCI概念", "标普道琼斯", "标普道琼斯A股",
            "富时罗素", "富时罗素概念", "沪深300", "证金持股", "央企国企改革", "国企改革", "转融券标的",
        }
        leaders: list[tuple[str, str, str, set[str], float, float, bool, str, str]] = []
        for sym, sim in self.sim_engines.items():
            meta = self.metas.get(sym)
            if not meta or is_market_index_symbol(sym, meta.name):
                continue
            lp = from_cents(sim.last_price_cents)
            pc = max(0.01, meta.prev_close)
            chg_pct = ((lp - pc) / pc) * 100.0
            is_lu = (len(sim.book.asks) == 0 and sim.last_price_cents >= sim.book.limit_up_cents)
            is_ld = (len(sim.book.bids) == 0 and sim.last_price_cents <= sim.book.limit_down_cents)
            tags = {t for t in meta.concept_tags if t and t not in generic_tags}
            if is_lu or sim.board_state in ("SEALED", "RESEALED") or chg_pct >= 3.0 or (sim.attention_score >= 55.0 and chg_pct >= 1.8):
                leaders.append((sym, meta.name, meta.sector, tags, chg_pct, sim.attention_score, is_lu, sim.board_state, "BULL_LEADER"))
            elif is_ld or sim.board_state == "BIG_NOODLE_DUMP" or chg_pct <= -4.5:
                leaders.append((sym, meta.name, meta.sector, tags, chg_pct, sim.attention_score, is_ld, sim.board_state, "BEAR_DRAG"))

        if not leaders:
            return {}

        out: dict[str, tuple[float, float, str]] = {}
        for p_sym, p_sim in self.sim_engines.items():
            p_meta = self.metas.get(p_sym)
            if not p_meta:
                continue
            p_lp = from_cents(p_sim.last_price_cents)
            p_pc = max(0.01, p_meta.prev_close)
            p_chg = ((p_lp - p_pc) / p_pc) * 100.0
            p_tags = {t for t in p_meta.concept_tags if t and t not in generic_tags}

            best_score = 0.0
            best_tuple = (0.0, 0.0, "")
            for l_sym, l_name, l_sec, l_tags, l_chg, l_att, l_extreme, l_bstate, l_dir in leaders:
                if l_sym == p_sym:
                    continue
                same_sec = bool(l_sec and l_sec != "综合" and l_sec == p_meta.sector)
                shared_concepts = l_tags & p_tags
                if not same_sec and not shared_concepts:
                    continue

                if l_dir == "BULL_LEADER" and (l_extreme or l_chg > p_chg + 0.8) and p_chg < 8.5:
                    # One-way contagion only: prevent two rallying stocks from mutually boosting each other to limit-up!
                    if (not l_extreme) and p_chg >= l_chg - 0.8:
                        continue
                    lim_p = max(5.0, self.metas[l_sym].limit_pct * 100.0)
                    strength = min(1.85, (max(0.0, l_chg) / lim_p) + (0.65 if l_extreme else 0.0) + (0.25 if l_bstate == "RESEALED" else 0.0))
                    if shared_concepts and not same_sec:
                        strength *= 0.85
                    p_elast = p_sim._discovery_elasticity()
                    # Risk-warning ST stocks are isolated from main-board leader contagion; quiet/red peers receive a
                    # radar attention nudge (<=8.0) and only unlock full FOMO contagion once the peer itself breaks out!
                    st_scale = 0.22 if p_meta.board == "ST" else 1.0
                    att_cap = 22.0 if p_chg >= 1.2 else 8.0
                    att_boost = round(min(att_cap, strength * 10.5 * p_elast * st_scale), 2)
                    drift_boost = round(min(0.00018, strength * 0.00009 * st_scale), 7)
                    score = att_boost + drift_boost * 100_000.0
                    if score > best_score:
                        best_score = score
                        best_tuple = (drift_boost, att_boost, l_name)
                elif l_dir == "BEAR_DRAG" and (l_chg < p_chg - 0.8) and p_chg > -7.5:
                    # Strictly one-way bear drag (only a deeper-falling leader drags a less-fallen peer) -> eliminates mutual -20% death spirals!
                    drag_mag = min(0.00014, (max(3.5, abs(l_chg)) / 10.0) * 0.00008 + (0.00004 if l_bstate == "BIG_NOODLE_DUMP" else 0.0))
                    score = drag_mag * 80_000.0
                    if score > best_score:
                        best_score = score
                        best_tuple = (-round(drag_mag, 7), 0.0, l_name)

            if best_score > 0:
                out[p_sym] = best_tuple
        return out

    def get_sector_contagion(self) -> SectorContagionResponse:
        """Return full real-time Sector/Concept Leader Contagion radar snapshot."""
        leaders_out: list[SectorLeaderInfo] = []
        peers_out: list[SectorPeerContagionItem] = []

        generic_tags_disp = {
            "融资融券", "沪股通", "深股通", "MSCI", "MSCI概念", "标普道琼斯", "标普道琼斯A股",
            "富时罗素", "富时罗素概念", "沪深300", "证金持股", "央企国企改革", "国企改革", "转融券标的",
        }
        leader_lookup: dict[str, tuple[str, str, set[str], float, bool, str, str]] = {}
        for sym, sim in self.sim_engines.items():
            meta = self.metas.get(sym)
            if not meta or is_market_index_symbol(sym, meta.name):
                continue
            lp = from_cents(sim.last_price_cents)
            pc = max(0.01, meta.prev_close)
            chg_pct = round(((lp - pc) / pc) * 100.0, 2)
            is_lu = (len(sim.book.asks) == 0 and sim.last_price_cents >= sim.book.limit_up_cents)
            is_ld = (len(sim.book.bids) == 0 and sim.last_price_cents <= sim.book.limit_down_cents)
            tags = {t for t in meta.concept_tags if t and t not in generic_tags_disp}
            direction: Optional[str] = None
            if is_lu or sim.board_state in ("SEALED", "RESEALED") or chg_pct >= 3.0 or (sim.attention_score >= 55.0 and chg_pct >= 1.8):
                direction = "BULL_LEADER"
            elif is_ld or sim.board_state == "BIG_NOODLE_DUMP" or chg_pct <= -4.5:
                direction = "BEAR_DRAG"
            if direction:
                leader_lookup[sym] = (meta.name, meta.sector, tags, chg_pct, is_lu, sim.board_state, direction)
                leaders_out.append(
                    SectorLeaderInfo(
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        concept_tags=list(meta.concept_tags),
                        change_pct=chg_pct,
                        attention_score=sim.attention_score,
                        board_state=sim.board_state,
                        is_limit_up=is_lu,
                        direction=direction,  # type: ignore[arg-type]
                    )
                )

        cmap = self.compute_sector_contagion_map()
        for p_sym, (drift_b, att_b, l_name) in cmap.items():
            p_meta = self.metas.get(p_sym)
            p_sim = self.sim_engines.get(p_sym)
            if not p_meta or not p_sim:
                continue
            l_sym_hit = next((k for k, v in leader_lookup.items() if v[0] == l_name), "")
            l_info = leader_lookup.get(l_sym_hit)
            shared_link = p_meta.sector
            if l_info:
                shared_tags = sorted(l_info[2] & set(p_meta.concept_tags))
                if shared_tags:
                    shared_link = f"{p_meta.sector}/{shared_tags[0]}" if p_meta.sector == l_info[1] else f"概念:{shared_tags[0]}"
            peers_out.append(
                SectorPeerContagionItem(
                    symbol=p_sym,
                    name=p_meta.name,
                    sector=p_meta.sector,
                    cap_tier=p_sim._cap_tier(),
                    leader_symbol=l_sym_hit,
                    leader_name=l_name,
                    shared_link=shared_link,
                    attention_boost=att_b,
                    drift_boost_bps=round(drift_b * 10_000.0, 3),
                    retail_entry_rate_mult=p_sim.retail_entry_rate_mult,
                    visibility_label=p_sim.visibility_label,
                )
            )

        leaders_out.sort(key=lambda x: (x.is_limit_up, abs(x.change_pct)), reverse=True)
        peers_out.sort(key=lambda x: (x.attention_boost, abs(x.drift_boost_bps)), reverse=True)
        if leaders_out:
            top = leaders_out[0]
            summary = f"当前监测到 {len(leaders_out)} 只板块异动龙头（领衔：{top.name} {top.change_pct:+.2f}%），正向/负向共振传导至 {len(peers_out)} 只同板块或同概念跟风标的。"
        else:
            summary = "当前自选池暂无显著板块龙头异动（涨跌幅均处常规震荡区间）。"
        return SectorContagionResponse(
            timestamp=time.time(),
            active_leaders=leaders_out,
            peer_resonances=peers_out,
            summary=summary,
        )

    async def get_sim_lhb_async(self, symbol: str):
        """Return live Simulated Dragon-Tiger List (仿真龙虎榜买卖前五席位) showing User vs HotMoney vs Inst vs Retail ranks."""
        meta = await self.ensure_symbol(symbol)
        return self.sim_engines[meta.symbol].get_sim_lhb()

    async def get_sim_capital_flow_async(self, symbol: str):
        """Return live real-time SIM 4-tier intraday Main-Force vs Retail Capital Flow (超大单/大单/中单/小单净流入与曲线)."""
        meta = await self.ensure_symbol(symbol)
        return self.sim_engines[meta.symbol].get_sim_capital_flow()

    async def get_market_regime_async(self, symbol: str):
        """Classify quantitative Market Regime (Hurst / Wilder ADX / Kaufman ER / Volatility Squeeze vs Expansion)."""
        meta = await self.ensure_symbol(symbol)
        bars = await self.get_klines_async(meta.symbol, period="1d")
        return compute_market_regime(meta, bars)

    async def get_chart_patterns_async(self, symbol: str):
        """Scan classic A-share candlestick, volume-price divergence & structural chart patterns."""
        meta = await self.ensure_symbol(symbol)
        bars = await self.get_klines_async(meta.symbol, period="1d")
        return detect_chart_patterns(meta, bars)

    async def get_key_levels_async(self, symbol: str):
        """Synthesize Intraday VWAP ±1σ/±2σ Bands, Chip Peaks, Floor Pivots, 20D Swings & L2 Walls."""
        meta = await self.ensure_symbol(symbol)
        sym = meta.symbol
        bars = await self.get_klines_async(sym, period="1d")
        snap = self.get_orderbook(sym)
        intraday = self.get_intraday(sym)
        sim = self.sim_engines.get(sym)
        c_peak = sim._chip_peak_cost if (sim and sim._chip_peak_cost > 0) else 0.0
        c_hi90 = sim._chip_cost_high_90 if (sim and sim._chip_cost_high_90 > 0) else 0.0
        c_lo90 = sim._chip_cost_low_90 if (sim and sim._chip_cost_low_90 > 0) else 0.0
        if c_peak <= 0 and len(bars) >= 10:
            try:
                cp = compute_chip_distribution(meta=meta, bars=bars, current_price=snap.last_price, num_bins=36)
                c_peak, c_hi90, c_lo90 = cp.peak_cost, cp.cost_high_90, cp.cost_low_90
            except Exception:
                pass
        return compute_key_levels(
            meta=meta,
            bars_1d=bars,
            intraday=intraday,
            snap=snap,
            chip_peak=c_peak,
            chip_high_90=c_hi90,
            chip_low_90=c_lo90,
        )

    async def inject_catalyst_async(self, req: CatalystShockRequest) -> CatalystShockResponse:
        """Inject a realistic breaking announcement/policy catalyst shock into SIM microstructure with optional sector contagion."""
        meta = await self.ensure_symbol(req.symbol)
        sym = meta.symbol
        sim = self.sim_engines[sym]
        direction, hl, shift_pct, att0, att1 = sim.inject_catalyst(
            catalyst_type=req.catalyst_type,
            intensity=req.intensity,
            headline=req.headline,
        )
        affected_peers: list[str] = []
        if req.propagate_to_sector:
            src_tags = set(meta.concept_tags)
            for p_sym, p_meta in self.metas.items():
                if p_sym == sym:
                    continue
                same_sec = bool(meta.sector and meta.sector != "综合" and p_meta.sector == meta.sector)
                shared_tag = bool(src_tags & set(p_meta.concept_tags))
                if same_sec or shared_tag:
                    p_sim = self.sim_engines.get(p_sym)
                    if p_sim is not None:
                        p_sim.apply_sector_impulse(
                            direction=1.0 if direction == "BULL" else -1.0,
                            strength=min(1.8, req.intensity * 0.85),
                            leader_name=meta.name,
                        )
                        if direction == "BULL":
                            p_sim.sector_contagion_boost = max(p_sim.sector_contagion_boost, round(min(22.0, 12.0 * req.intensity), 2))
                            p_sim.sector_contagion_source = meta.name
                            p_sim._emit_radar_event(
                                "SECTOR_RESONANCE", "催化板块共振", "BULL",
                                f"🔗 受「{meta.name}」突发利好催化传导，{p_meta.name}获板块跟风资金关注！",
                                cooldown_sec=5.0,
                            )
                        affected_peers.append(p_sym)

        self.hub.emit(
            "SIM_CATALYST_INJECTED",
            f"{hl}（公允价偏移 {shift_pct:+.2f}%，热度 {att0:.0f}→{att1:.0f}，共振 {len(affected_peers)} 只同板块标的）",
            symbol=sym,
            source="SIM:CATALYST",
            payload={"catalyst_type": req.catalyst_type, "direction": direction, "shift_pct": shift_pct, "peers": affected_peers},
        )
        await self._broadcast_state_frame(include_account=False)
        summary = (
            f"已向 {meta.name}({sym}) 注入「{req.catalyst_type}」({direction}) 催化剂：公允价瞬时偏移 {shift_pct:+.2f}%，"
            f"市场曝光热度 {att0:.1f} → {att1:.1f}（散户入场率 {sim.retail_entry_rate_mult:.2f}x），"
            f"同步向 {len(affected_peers)} 只同板块/概念标的传导共振冲击。"
        )
        return CatalystShockResponse(
            symbol=sym,
            name=meta.name,
            catalyst_type=req.catalyst_type,
            headline=hl,
            direction=direction,  # type: ignore[arg-type]
            fair_value_shift_pct=shift_pct,
            attention_before=att0,
            attention_after=att1,
            retail_entry_rate_mult=sim.retail_entry_rate_mult,
            affected_sector_peers=affected_peers,
            summary=summary,
        )

    def get_shortline_radar(
        self,
        symbol: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 50,
    ) -> ShortlineRadarResponse:
        """Aggregate chronological Short-Line Sprite anomaly events across all watchlist symbols (同花顺短线精灵全市场实时异动流)."""
        sym_filter = normalize_symbol(symbol) if symbol else None
        etype_filter = event_type.upper() if event_type else None
        index_codes = {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
        events: list[ShortlineRadarEvent] = []
        for s, sim in self.sim_engines.items():
            if sym_filter:
                if s != sym_filter:
                    continue
            else:
                meta_s = self.metas.get(s)
                if s in index_codes or (meta_s is not None and "指数" in meta_s.name):
                    continue
            for ev in sim.radar_events:
                if etype_filter and ev.event_type != etype_filter:
                    continue
                events.append(ev)
        events.sort(key=lambda e: e.timestamp, reverse=True)
        lim = max(1, min(200, int(limit)))
        return ShortlineRadarResponse(
            timestamp=time.time(),
            total_count=len(events),
            events=events[:lim],
        )

    async def get_emotion_cycle_async(self) -> EmotionCycleResponse:
        """
        Authentic Five-Stage A-Share Short-Line Emotion Cycle Thermometer (冰点/修复/发酵/高潮/退潮分歧):
        Fuses live exchange limit-up/down breadth & max board streak with live SIM watchlist attention/board metrics!
        """
        live_lu = 0
        live_ld = 0
        live_streak = 0
        try:
            br = await self.get_market_breadth_async(pool_limit=16)
            live_lu = int(br.limit_up_count or 0)
            live_ld = int(br.limit_down_count or 0)
            live_streak = int(br.max_streak or 0)
        except Exception:
            pass
        if live_lu == 0 and live_ld == 0:
            try:
                sl = await self.get_streak_ladder_async()
                live_lu = int(sl.sealed_limit_up_count or 0)
                live_ld = int(sl.limit_down_count or 0)
                live_streak = int(sl.max_streak or 0)
            except Exception:
                pass

        sims = list(self.sim_engines.values())
        n = max(1, len(sims))
        sim_sealed_up = sum(1 for s in sims if s.board_state in ("SEALED", "RESEALED") or (len(s.book.asks) == 0 and s.last_price_cents >= s.book.limit_up_cents))
        sim_broken = sum(1 for s in sims if s.broken_board_count > 0)
        sim_big_noodle = sum(1 for s in sims if s.board_state == "BIG_NOODLE_DUMP")
        sim_touched = sum(1 for s in sims if s.limit_up_touched or s.board_state in ("SEALED", "RESEALED", "BROKEN_BATTLE", "BIG_NOODLE_DUMP"))
        seal_rate = round((sim_sealed_up / sim_touched) * 100.0, 1) if sim_touched > 0 else 100.0
        avg_att = round(sum(s.attention_score for s in sims) / n, 1)
        avg_ret_m = round(sum(s.retail_entry_rate_mult for s in sims) / n, 2)

        # Compute composite 0..100 emotion score
        if live_lu + live_ld > 0:
            breadth_ratio = live_lu / max(1, live_lu + live_ld)
            breadth_score = min(100.0, breadth_ratio * 65.0 + min(35.0, live_lu * 0.45 + live_streak * 4.5))
        else:
            breadth_score = 45.0
        sim_score = min(
            100.0,
            max(
                5.0,
                avg_att * 0.65
                + sim_sealed_up * 16.0
                + (avg_ret_m - 1.0) * 12.0
                - sim_big_noodle * 22.0
                - max(0, sim_broken - sim_sealed_up) * 10.0,
            ),
        )
        # Weight live market breadth 55% + live SIM arena temperature 45% (if SIM has active board battles, give SIM more voice!)
        w_sim = 0.72 if (sim_touched > 0 or avg_att >= 40.0) else 0.40
        score = round(max(0.0, min(100.0, (1.0 - w_sim) * breadth_score + w_sim * sim_score)), 1)

        if sim_big_noodle >= 1 or (sim_touched >= 2 and seal_rate < 55.0) or (live_ld >= 25 and live_ld > live_lu * 0.6):
            stage = "DIVERGENCE_EBB"
            stage_cn = "退潮分歧期（谨防高位大面）"
            pos_cap = 25.0
            playbook = "高位炸板亏钱效应扩散！严控仓位 ≤25%，坚决回避跟风杂毛与弱封板，轻仓防守等待冰点。"
        elif score < 24.0:
            stage = "ICE_POINT"
            stage_cn = "冰点恐慌期（物极必反蓄势）"
            pos_cap = 20.0
            playbook = "市场处于情绪冰点，连板高度受压。保持 ≤20% 轻仓试错，紧盯次日首板抗跌先手龙头。"
        elif score < 46.0:
            stage = "RECOVERY"
            stage_cn = "修复启动期（破冰试错）"
            pos_cap = 45.0
            playbook = "情绪由冷转暖，聚焦率先登上涨幅榜/突破筹码峰的中小盘核心先锋，半仓试错分批建仓。"
        elif score < 72.0:
            stage = "FERMENTATION"
            stage_cn = "发酵主升期（赚钱效应扩散）"
            pos_cap = 75.0
            playbook = "主线共振发酵、散户入场加速，可积极参与板块龙头及低位补涨共振标的（仓位上限 75%）。"
        else:
            stage = "CLIMAX"
            stage_cn = "高潮加速期（一致性亢奋）"
            pos_cap = 55.0
            playbook = "情绪进入高潮一致性阶段，只去弱留强紧抱核心龙头，防范次日分化兑现与尾盘抢跑。"

        summary = (
            f"🌡 A股短线情绪温度 {score:.1f}/100【{stage_cn}】：实盘全市场涨停 {live_lu} 家 / 跌停 {live_ld} 家（最高 {live_streak} 连板）；"
            f"当前仿真池封板 {sim_sealed_up} 只 / 炸板 {sim_broken} 只 / 大面 {sim_big_noodle} 只（封板成功率 {seal_rate:.0f}%，均热度 {avg_att:.1f}）。"
            f"建议仓位上限 {pos_cap:.0f}%。"
        )
        return EmotionCycleResponse(
            timestamp=time.time(),
            emotion_score=score,
            cycle_stage=stage,  # type: ignore[arg-type]
            cycle_cn=stage_cn,
            live_limit_up_count=live_lu,
            live_limit_down_count=live_ld,
            live_max_streak=live_streak,
            sim_sealed_up_count=sim_sealed_up,
            sim_broken_board_count=sim_broken,
            sim_big_noodle_count=sim_big_noodle,
            sim_seal_success_rate_pct=seal_rate,
            avg_attention_score=avg_att,
            avg_retail_entry_mult=avg_ret_m,
            suggested_position_cap_pct=pos_cap,
            strategy_playbook=playbook,
            summary=summary,
        )

    def get_portfolio_attribution(self):
        """Institutional Portfolio Risk, Sector/Cap-Tier/Board Exposure & Liquidity Days-to-Liquidate Attribution."""
        acct = self.get_account_snapshot()
        short_book = self.get_short_book()
        syms = {p.symbol for p in acct.positions if p.total_qty > 0} | {s.symbol for s in short_book.positions if s.short_qty > 0}
        obs = {s: self.get_orderbook(s) for s in syms if s in self.metas}
        return compute_portfolio_attribution(
            account_id=self.active_account_id,
            acct_snap=acct,
            short_book=short_book,
            metas=self.metas,
            sim_engines=self.sim_engines,
            orderbooks=obs,
        )

    async def hydrate_hot_stocks_async(self, req: HydrateHotStocksRequest) -> HydrateHotStocksResponse:
        """
        Pull real live 同花顺人气热榜 Top 100, filter by target cap tiers (e.g., MICRO/SMALL/MID),
        hydrate each stock's dedicated real Tencent tick cadence & 20D volume DNA, and optionally add to watchlist!
        """
        hr = await self.get_ths_hot_rank_async(limit=100)
        tier_filter = {t.upper() for t in (req.cap_tiers or []) if t}
        candidates = [it for it in hr.items if it.symbol]
        scanned = len(candidates)

        # Fetch quotes in one fast batch for top 40 hot stocks so we can filter cap_tier cleanly before deep hydration!
        top_syms = [it.symbol for it in candidates[:40]]
        quotes = await self.feed.fetch_quotes_batch(top_syms) if top_syms else {}
        hr_map = {it.symbol: it for it in candidates}

        # Pre-filter candidate shortlist by estimated cap tier and hydrate concurrently (5x faster!)
        shortlist: list[tuple[Any, Any, float, float]] = []
        for it in candidates[:40]:
            q = quotes.get(it.symbol)
            if not q or q.last_price <= 0:
                continue
            fcap = float(q.float_cap_yi or 0.0)
            turn = max(float(q.total_turnover or 0.0), fcap * 1e8 * 0.015)
            est_band = turn * 0.0038 + fcap * 1_500.0
            est_tier = "MICRO" if est_band < 450_000 else ("SMALL" if est_band < 3_000_000 else ("MID" if est_band < 15_000_000 else "MEGA"))
            if tier_filter and est_tier not in tier_filter:
                continue
            shortlist.append((it, q, fcap, est_band))
            if len(shortlist) >= min(14, max(req.limit + 3, int(req.limit * 1.6))):
                break

        sem = asyncio.Semaphore(5)

        async def _hydrate_one(entry: tuple[Any, Any, float, float]) -> Optional[HydratedHotStockItem]:
            it, q, fcap, est_band = entry
            async with sem:
                try:
                    if req.add_to_watchlist:
                        meta = await self.ensure_symbol(it.symbol)
                        if it.concept_tags:
                            meta.concept_tags = list(dict.fromkeys(list(meta.concept_tags) + list(it.concept_tags)))[:8]
                        self._enrich_thematic_sector(it.symbol)
                        prof = await self.get_stock_volume_profile_async(it.symbol)
                        sim = self.sim_engines.get(it.symbol)
                        band_1p = round(sim._band_1pct_rmb(), 2) if sim else round(est_band, 2)
                    else:
                        prof = await self.feed.fetch_stock_volume_profile(
                            it.symbol, name=it.name or q.name, float_cap_yi=fcap, hot_rank_map=hr_map, live_quote=q,
                        )
                        band_1p = round(prof.adv_20d_rmb * 0.0038 + prof.float_cap_yi * 1_500.0, 2)
                    if tier_filter and prof.cap_tier not in tier_filter:
                        return None
                    return HydratedHotStockItem(
                        symbol=prof.symbol,
                        name=prof.name,
                        ths_hot_rank=it.rank,
                        change_pct=it.change_pct,
                        cap_tier=prof.cap_tier,
                        float_cap_yi=prof.float_cap_yi,
                        adv_20d_rmb=prof.adv_20d_rmb,
                        real_trades_per_min=prof.real_trades_per_min,
                        tick_lots_median=prof.tick_lots_median,
                        retail_trade_share_pct=prof.retail_trade_share_pct,
                        band_1pct_rmb=band_1p,
                        concept_tags=list(it.concept_tags),
                        popularity_tag=it.popularity_tag,
                    )
                except Exception:
                    return None

        results_raw = await asyncio.gather(*(_hydrate_one(e) for e in shortlist), return_exceptions=True)
        matched_items: list[HydratedHotStockItem] = [
            r for r in results_raw if isinstance(r, HydratedHotStockItem)
        ][: req.limit]

        tier_desc = "/".join(sorted(tier_filter)) if tier_filter else "全盘面"
        summary = f"已从同花顺人气热榜扫描 {scanned} 只热门股，成功拉取并标定 {len(matched_items)} 只 [{tier_desc}] 标的真实逐笔量能 DNA。"
        return HydrateHotStocksResponse(
            timestamp=time.time(),
            scanned_hot_count=scanned,
            hydrated_count=len(matched_items),
            items=matched_items,
            summary=summary,
        )

    def _symbol_has_user_activity(self, symbol: str) -> bool:
        """True if user holds an active position or resting limit order in `symbol`."""
        pos = self.account.positions.get(symbol)
        if pos is not None and pos.total_qty > 0:
            return True
        if self.account.get_orders(active_only=True, symbol=symbol):
            return True
        sp = self.account.short_positions.get(symbol)
        if sp is not None and sp.total_qty > 0:
            return True
        return False

    def _build_live_calibration_diff(
        self,
        sym: str,
        live_quote: Optional[object] = None,
        book_valid_override: Optional[bool] = None,
    ) -> LiveCalibrationSymbolDiff:
        meta = self.metas[sym]
        sim = self.sim_engines[sym]
        live = self.live_engines.get(sym)
        sim_snap = sim.snapshot()
        sim_a5 = sum(l.price * l.volume for l in sim_snap.asks[:5])
        sim_b5 = sum(l.price * l.volume for l in sim_snap.bids[:5])
        sim_l5 = round((sim_a5 + sim_b5) / 2.0, 2)
        sim_spr_bps = 0.0
        if sim_snap.asks and sim_snap.bids and sim_snap.asks[0].price > sim_snap.bids[0].price > 0:
            mid_s = (sim_snap.asks[0].price + sim_snap.bids[0].price) / 2.0
            sim_spr_bps = round(((sim_snap.asks[0].price - sim_snap.bids[0].price) / mid_s) * 10_000.0, 2)

        lq = live_quote or (live.last_quote if live is not None else None)
        live_px = float(getattr(lq, "last_price", 0.0) or sim._live_last_price or 0.0)
        live_prev = float(getattr(lq, "prev_close", 0.0) or meta.prev_close or 0.0)
        live_chg = round(((live_px - live_prev) / live_prev) * 100.0, 2) if (live_px > 0 and live_prev > 0) else sim._live_change_pct
        live_vr = round(float(getattr(lq, "volume_ratio", 0.0) or sim._live_volume_ratio or 1.0), 2)
        live_turn_wan = round(float(getattr(lq, "total_turnover", 0.0) or 0.0) / 1e4, 2)

        book_valid = False
        live_l5 = round(sim._live_l5_avg_rmb_ema, 2)
        live_spr_bps = round(sim._live_spread_bps_ema, 2)
        if lq is not None and (getattr(lq, "asks", None) or getattr(lq, "bids", None)):
            ok_v, l5_v, _l1p, spr_v, _w = validate_continuous_orderbook(
                asks=getattr(lq, "asks", []),
                bids=getattr(lq, "bids", []),
                last_price=live_px,
                limit_down=float(getattr(lq, "limit_down", 0.0) or meta.limit_down),
                limit_up=float(getattr(lq, "limit_up", 0.0) or meta.limit_up),
                max_l1_share_pct=72.0,
            )
            book_valid = ok_v
            if ok_v:
                live_l5 = l5_v
                live_spr_bps = spr_v
        if book_valid_override is not None:
            book_valid = book_valid_override

        l5_ratio = round(sim_l5 / live_l5, 2) if (live_l5 > 0 and sim_l5 > 0) else None
        vp = sim.volume_profile
        adv20_wan = round((sim._adv_20d_rmb if sim._adv_20d_rmb > 0 else sim._effective_daily_turnover_rmb()) / 1e4, 1)
        live_tpm = round(vp.real_trades_per_min if vp else sim._calibrated_trades_per_min, 2)
        sim_eff_tpm = round(sim._calibrated_trades_per_min * sim.retail_entry_rate_mult, 2)
        ret_share = round(vp.retail_trade_share_pct if vp else (sim._base_retail_share * 100.0), 1)

        if book_valid and l5_ratio is not None:
            if 0.65 <= l5_ratio <= 1.55:
                st_lbl = "盘中实盘五档精准对齐"
            else:
                st_lbl = f"盘中五档已锚定(SIM/LIVE={l5_ratio:.2f}x)"
        elif live_l5 > 0:
            st_lbl = "已复用最近连续竞价实盘深度"
        elif vp is not None:
            st_lbl = "20日K线+腾讯逐笔量能标定"
        else:
            st_lbl = "市值/成交额基线标定"

        return LiveCalibrationSymbolDiff(
            symbol=sym,
            name=meta.name,
            cap_tier=sim._cap_tier(),
            live_price=round(live_px, 2),
            sim_price=round(sim_snap.last_price, 2),
            live_change_pct=live_chg,
            live_volume_ratio=live_vr,
            live_turnover_wan=live_turn_wan,
            adv_20d_wan=adv20_wan,
            live_l5_rmb=live_l5,
            sim_l5_rmb=sim_l5,
            l5_ratio_sim_to_live=l5_ratio,
            live_spread_bps=live_spr_bps,
            sim_spread_bps=sim_spr_bps,
            live_trades_per_min=live_tpm,
            sim_effective_tpm=sim_eff_tpm,
            live_retail_share_pct=ret_share,
            ths_hot_rank=sim._ths_hot_rank,
            book_valid_continuous=book_valid,
            calibration_status=st_lbl,
        )

    def _compile_calibration_report(
        self,
        items: list[LiveCalibrationSymbolDiff],
        hot_synced: int = 0,
    ) -> LiveCalibrationReportResponse:
        cont_samples = sum(1 for x in items if x.book_valid_continuous)
        depth_scores: list[float] = []
        tpm_scores: list[float] = []
        for x in items:
            if x.l5_ratio_sim_to_live is not None and x.l5_ratio_sim_to_live > 0:
                r = x.l5_ratio_sim_to_live
                fid = min(r, 1.0 / r) * 100.0
                depth_scores.append(fid)
            if x.live_trades_per_min > 0 and x.sim_effective_tpm > 0:
                rt = x.sim_effective_tpm / x.live_trades_per_min
                tpm_scores.append(min(rt, 1.0 / rt) * 100.0)
        avg_d = round(sum(depth_scores) / len(depth_scores), 1) if depth_scores else 0.0
        avg_t = round(sum(tpm_scores) / len(tpm_scores), 1) if tpm_scores else 0.0
        phase = get_cn_market_status()
        summary = (
            f"实盘标定完成({phase} {now_cn_str()})：共标定 {len(items)} 只标的（连续竞价有效五档样本 {cont_samples} 只，"
            f"同花顺热榜联动 {hot_synced} 只）；五档深度拟合度 {avg_d:.1f}%，逐笔频率拟合度 {avg_t:.1f}%。"
        )
        return LiveCalibrationReportResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_phase=phase,
            calibrated_count=len(items),
            continuous_book_samples=cont_samples,
            hot_stocks_synced=hot_synced,
            avg_depth_fidelity_pct=avg_d,
            avg_tpm_fidelity_pct=avg_t,
            auto_sync_enabled=self._live_auto_cal_enabled,
            last_auto_sync_at=self._last_live_cal_ts,
            items=items,
            summary=summary,
        )

    async def calibrate_sim_from_live_async(
        self,
        req: Optional[LiveCalibrationRequest] = None,
    ) -> LiveCalibrationReportResponse:
        """
        Live-Session Real-Market Microstructure Calibrator ("抄实盘数据更新拟真盘"):
        1) Fetches live 同花顺人气热榜 & optionally ensures top active small/mid-cap hot stocks are loaded.
        2) Batch-fetches real live Tencent L5 orderbook quotes for all target stocks.
        3) Refreshes real live elapsed-minute tick cadence, lot quantiles & continuous-trading L5 shape.
        4) Non-destructively mirrors real microstructure into every SimStockEngine (preserving user orders/positions),
           persists snapshot to `data/market_cache/live_calibration.json`, and returns side-by-side SIM vs LIVE fidelity!
        """
        r = req or LiveCalibrationRequest()
        target_syms: list[str] = []
        raw_syms = list(r.symbols) if r.symbols else list(self.watchlist)
        for s in raw_syms[:30]:
            try:
                m = await self.ensure_symbol(s)
                if m.symbol not in target_syms:
                    target_syms.append(m.symbol)
            except Exception:
                continue

        # Fetch live THS Hot Rank to capture surging real-world small/mid-caps & concept tags!
        hr_map: dict[str, Any] = {}
        hot_synced = 0
        try:
            hr = await self.get_ths_hot_rank_async(limit=60)
            hr_map = {it.symbol: it for it in hr.items if it.symbol}
            if r.include_hot_top_n > 0:
                added_hot = 0
                for it in hr.items:
                    if added_hot >= r.include_hot_top_n:
                        break
                    if it.symbol not in target_syms:
                        try:
                            m = await self.ensure_symbol(it.symbol)
                            if it.concept_tags:
                                m.concept_tags = list(it.concept_tags)[:5]
                            self._enrich_thematic_sector(m.symbol)
                            target_syms.append(m.symbol)
                            added_hot += 1
                        except Exception:
                            continue
                    else:
                        if it.concept_tags and it.symbol in self.metas:
                            self.metas[it.symbol].concept_tags = list(it.concept_tags)[:5]
                            self._enrich_thematic_sector(it.symbol)
                        added_hot += 1
        except Exception:
            hr_map = {}

        # Batch fetch real live quotes across all target symbols in one fast call
        quotes = await self.feed.fetch_quotes_batch(target_syms) if target_syms else {}
        for sym, q in quotes.items():
            if sym in self.live_engines:
                self.live_engines[sym].on_quote(q)

        # Optionally refresh per-stock live tick cadence & 20D K-line DNA concurrently (bounded semaphore)
        profiles: dict[str, Any] = {}
        if r.refresh_profiles and target_syms:
            sem = asyncio.Semaphore(5)

            async def _fetch_one(sym: str) -> None:
                async with sem:
                    try:
                        q = quotes.get(sym)
                        meta = self.metas[sym]
                        sim = self.sim_engines[sym]
                        # Always hydrate real 1d K-lines so synthetic fallback bars never distort ADV20!
                        real_bars = await self.feed.fetch_klines(sym, period="1d", count=30)
                        if real_bars:
                            sim.klines_1d = list(real_bars)
                            sim._calibrate_from_klines(real_bars)
                            if sym in self.live_engines:
                                self.live_engines[sym].klines_1d = list(real_bars)
                        prof = await self.feed.fetch_stock_volume_profile(
                            symbol=sym,
                            name=meta.name,
                            klines_1d=real_bars or sim.klines_1d or None,
                            float_cap_yi=(q.float_cap_yi if q and q.float_cap_yi > 0 else meta.float_cap_yi),
                            hot_rank_map=hr_map or None,
                            live_quote=q,
                        )
                        profiles[sym] = prof
                        self._volume_profile_cache[sym] = (time.time(), prof)
                    except Exception:
                        pass

            await asyncio.gather(*(_fetch_one(s) for s in target_syms), return_exceptions=True)

        items: list[LiveCalibrationSymbolDiff] = []
        for sym in target_syms:
            sim = self.sim_engines.get(sym)
            if sim is None:
                continue
            q = quotes.get(sym)
            hr_item = hr_map.get(sym)
            if hr_item is not None:
                hot_synced += 1
            book_valid_ov: Optional[bool] = None
            if q is not None:
                res = sim.sync_live_microstructure(
                    live_quote=q,
                    profile=profiles.get(sym),
                    ths_hot_rank=(hr_item.rank if hr_item else None),
                    ths_hot_score=(hr_item.hot_score if hr_item else 0.0),
                    concept_tags=(hr_item.concept_tags if hr_item else None),
                    sync_price=r.sync_prices,
                    has_user_activity=self._symbol_has_user_activity(sym),
                )
                book_valid_ov = bool(res.get("book_valid_continuous"))
            elif sym in profiles:
                sim.apply_volume_profile(profiles[sym])
            items.append(self._build_live_calibration_diff(sym, live_quote=q, book_valid_override=book_valid_ov))

        self._last_live_cal_ts = time.time()
        if r.sync_intraday and target_syms:
            try:
                await self.sync_live_intraday_async(
                    SyncLiveIntradayRequest(symbols=target_syms, skip_user_active=True)
                )
            except Exception:
                pass
        report = self._compile_calibration_report(items, hot_synced=hot_synced)
        self._record_fidelity_point(report)

        # Persist calibration report atomically outside pytest so operators can inspect live fidelity history
        import os as _os
        if "PYTEST_CURRENT_TEST" not in _os.environ and _os.environ.get("THS_SIM_DISABLE_PERSIST") != "1":
            try:
                import json as _json
                cal_dir = Path(__file__).resolve().parent.parent.parent / "data" / "market_cache"
                cal_dir.mkdir(parents=True, exist_ok=True)
                cal_file = cal_dir / "live_calibration.json"
                tmp = cal_file.with_suffix(".tmp")
                tmp.write_text(_json.dumps(report.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
                _os.replace(tmp, cal_file)
            except Exception:
                pass

        self.hub.emit(
            "LIVE_CALIBRATION_SYNC",
            report.summary,
            payload={
                "calibrated_count": report.calibrated_count,
                "continuous_book_samples": report.continuous_book_samples,
                "avg_depth_fidelity_pct": report.avg_depth_fidelity_pct,
                "avg_tpm_fidelity_pct": report.avg_tpm_fidelity_pct,
            },
        )
        return report

    def get_live_calibration_report(self, symbols: Optional[list[str]] = None) -> LiveCalibrationReportResponse:
        """Zero-network instant side-by-side SIM vs LIVE microstructure calibration report."""
        bench_syms = {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
        if symbols is not None:
            syms = [normalize_symbol(s) for s in symbols if normalize_symbol(s) in self.sim_engines]
        else:
            syms = [
                normalize_symbol(s)
                for s in self.watchlist
                if normalize_symbol(s) in self.sim_engines
                and normalize_symbol(s) not in bench_syms
                and "指数" not in (self.metas.get(normalize_symbol(s)).name if self.metas.get(normalize_symbol(s)) else "")
            ]
        items = [self._build_live_calibration_diff(s) for s in syms]
        hot_n = sum(1 for x in items if x.ths_hot_rank is not None)
        return self._compile_calibration_report(items, hot_synced=hot_n)

    @staticmethod
    def _expand_sector_tokens(sector: str, concept_tags: list[str]) -> list[str]:
        SECTOR_ALIASES: dict[str, tuple[str, ...]] = {
            "金融": ("银行", "证券", "保险", "多元金融", "金融"),
            "消费": ("酿酒", "白酒", "食品", "饮料", "家电", "零售", "消费"),
            "科技": ("半导体", "芯片", "计算机", "软件", "电子", "电子信息", "通信", "算力", "AI"),
            "半导体": ("芯片", "电子", "电子信息", "集成电路", "算力", "科技"),
            "人工智能": ("AI", "算力", "软件", "计算机", "电子信息", "华为", "机器人"),
            "新能源": ("电池", "光伏", "风电", "锂电", "汽车", "电力", "能源"),
            "汽车": ("新能源", "整车", "汽配", "无人驾驶"),
            "医药": ("医疗", "创新药", "生物", "中药", "医药"),
            "军工": ("国防", "航空", "航天", "军工"),
            "周期": ("有色", "煤炭", "石油", "化工", "钢铁", "黄金"),
        }
        expanded: list[str] = []
        for tag in [sector, *(concept_tags or [])]:
            t_clean = str(tag or "").strip()
            if not t_clean:
                continue
            expanded.append(t_clean)
            for k, aliases in SECTOR_ALIASES.items():
                if k in t_clean or t_clean in aliases:
                    expanded.extend(aliases)
        return list(dict.fromkeys(expanded))

    def _sector_live_wind_for(self, symbol: str) -> float:
        """Lookup bounded per-tick real-market sector/concept wind drift for `symbol` with A-share alias matching."""
        meta = self.metas.get(symbol)
        if not meta or not self._live_sector_drift_map:
            return 0.0
        matched: list[float] = []
        for t_clean in self._expand_sector_tokens(meta.sector, meta.concept_tags or []):
            if t_clean in self._live_sector_drift_map:
                matched.append(self._live_sector_drift_map[t_clean])
                continue
            for sec_k, drift_v in self._live_sector_drift_map.items():
                if (len(t_clean) >= 2 and t_clean[:2] in sec_k) or (len(sec_k) >= 2 and sec_k[:2] in t_clean):
                    matched.append(drift_v)
                    break
        if not matched:
            return 0.0
        avg_d = sum(matched) / len(matched)
        return max(-0.00008, min(0.00008, avg_d))

    def _live_shadow_pull_for(self, symbol: str) -> float:
        """Gentle fair-value mean-reversion pull toward real live percentage change when LIVE_SHADOW is active."""
        sim = self.sim_engines.get(symbol)
        live = self.live_engines.get(symbol)
        if sim is None or live is None or live.last_quote is None:
            return 0.0
        q = live.last_quote
        if q.last_price <= 0 or q.prev_close <= 0:
            return 0.0
        live_chg = (q.last_price - q.prev_close) / q.prev_close
        sim_px = from_cents(sim.last_price_cents)
        pc = max(0.01, sim.meta.prev_close)
        sim_chg = (sim_px - pc) / pc
        gap = live_chg - sim_chg
        # Bounded smooth pull (never teleports over resting limit orders!)
        return max(-0.00035, min(0.00035, gap * 0.015 * max(0.0, min(1.0, self.live_shadow_strength))))

    async def sync_live_market_wind_async(
        self,
        req: Optional[LiveWindSyncRequest] = None,
    ) -> LiveMarketWindResponse:
        """
        Real-Time Live A-Share Market Wind & Sector Regime Mirror ("实盘大盘与板块风口实时同步引擎"):
        1) Aggregates live 上证/深成/创业板/科创50 index returns + real limit-up/down breadth.
        2) Pulls real live industry & concept sector capital flows + THS hot concept tags.
        3) Maps real live sector tailwind/headwind into bounded SIM per-tick drift biases so SIM sector rotation
           breathes in real time with the actual running Chinese A-share market!
        """
        r = req or LiveWindSyncRequest()
        if r.mirror_live_wind is not None:
            self.mirror_live_wind = bool(r.mirror_live_wind)
        if r.live_shadow_enabled is not None:
            self.live_shadow_enabled = bool(r.live_shadow_enabled)
        if r.shadow_strength is not None:
            self.live_shadow_strength = round(max(0.0, min(1.0, float(r.shadow_strength))), 3)

        if not r.refresh_now and self._live_wind_snapshot is not None:
            snap = self._live_wind_snapshot.model_copy(
                update={
                    "timestamp": time.time(),
                    "cst_time": now_cn_str(),
                    "mirror_live_wind": self.mirror_live_wind,
                    "live_shadow_enabled": self.live_shadow_enabled,
                    "shadow_strength": self.live_shadow_strength,
                }
            )
            self._live_wind_snapshot = snap
            return snap

        # 1. Refresh live index quotes if missing or stale
        idx_syms = list(self.indices.keys())
        if idx_syms:
            try:
                iq = await self.feed.fetch_quotes_batch(idx_syms)
                if iq:
                    self._update_indices_from_quotes(iq)
            except Exception:
                pass
        idx_chgs = [float(v.get("change_pct", 0.0)) for v in self.indices.values() if float(v.get("last_price", 0.0)) > 0]
        comp_chg = round(sum(idx_chgs) / len(idx_chgs), 2) if idx_chgs else 0.0

        # 2. Fetch live limit-up/down breadth, industry/concept sector flows, and THS hot concepts concurrently
        lu_cnt, ld_cnt, max_stk = 0, 0, 0
        sec_items_raw: list[Any] = []
        hot_concepts: list[str] = []
        try:
            breadth_res, sec_ind, hr_res = await asyncio.gather(
                self.get_market_breadth_async(pool_limit=12),
                self.get_sector_flows_async(board_type="INDUSTRY", limit=12),
                self.get_ths_hot_rank_async(limit=30),
                return_exceptions=True,
            )
            if not isinstance(breadth_res, Exception) and breadth_res is not None:
                lu_cnt = int(getattr(breadth_res, "limit_up_count", 0) or 0)
                ld_cnt = int(getattr(breadth_res, "limit_down_count", 0) or 0)
                max_stk = int(getattr(breadth_res, "max_streak", 0) or 0)
            if not isinstance(sec_ind, Exception) and sec_ind is not None:
                sec_items_raw = list(sec_ind.top_inflows or []) + list(sec_ind.top_outflows or [])
            if not isinstance(hr_res, Exception) and hr_res is not None:
                c_counts: dict[str, int] = {}
                for it in hr_res.items:
                    for ct in it.concept_tags or []:
                        c_counts[ct] = c_counts.get(ct, 0) + 1
                hot_concepts = [k for k, _ in sorted(c_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]]
        except Exception:
            pass

        # 3. Compute market-wide regime & bounded per-tick drift bias
        breadth_score = ((lu_cnt - ld_cnt) / max(10.0, float(lu_cnt + ld_cnt))) * 1.2 if (lu_cnt + ld_cnt) > 0 else 0.0
        composite_signal = comp_chg * 0.65 + breadth_score * 0.85
        if composite_signal >= 1.2:
            regime = "STRONG_BULL"
        elif composite_signal >= 0.30:
            regime = "MILD_BULL"
        elif composite_signal <= -1.2:
            regime = "PANIC_SELL"
        elif composite_signal <= -0.30:
            regime = "MILD_BEAR"
        else:
            regime = "ROTATION"

        mkt_drift = max(-0.000045, min(0.000045, composite_signal * 0.000018))
        self._live_market_drift_bias = mkt_drift

        # 4. Build per-sector live wind map & match against active SIM watchlist symbols
        seen_sec: set[str] = set()
        bull_list: list[LiveSectorWindItem] = []
        bear_list: list[LiveSectorWindItem] = []
        new_sec_map: dict[str, float] = {}

        for row in sec_items_raw:
            sname = str(getattr(row, "name", "") or "").strip()
            if not sname or sname in seen_sec:
                continue
            seen_sec.add(sname)
            s_chg = float(getattr(row, "change_pct", 0.0) or 0.0)
            s_net = float(getattr(row, "net_flow_rmb", 0.0) or 0.0)
            w_score = round(max(-100.0, min(100.0, s_chg * 16.0 + (s_net / 1e8) * 1.8)), 1)
            s_drift = max(-0.000075, min(0.000075, (w_score / 100.0) * 0.000065))
            new_sec_map[sname] = s_drift
            matched_syms = [
                s
                for s, m in self.metas.items()
                if any(
                    (tok[:2] in sname or sname[:2] in tok)
                    for tok in self._expand_sector_tokens(m.sector, m.concept_tags or [])
                    if len(tok) >= 2
                )
            ]
            item = LiveSectorWindItem(
                sector=sname,
                change_pct=round(s_chg, 2),
                net_flow_rmb=round(s_net, 2),
                wind_score=w_score,
                drift_bias_bps=round(s_drift * 10_000.0, 3),
                lead_name=str(getattr(row, "lead_name", "") or ""),
                lead_change_pct=round(float(getattr(row, "lead_change_pct", 0.0) or 0.0), 2),
                matched_sim_symbols=matched_syms[:8],
            )
            if w_score >= 0:
                bull_list.append(item)
            else:
                bear_list.append(item)

        # Boost hot concepts observed right now in THS Hot Rank Top 30
        for idx_c, cname in enumerate(hot_concepts[:6]):
            boost_d = max(0.000018, 0.000050 - idx_c * 0.000005)
            new_sec_map[cname] = max(new_sec_map.get(cname, 0.0), boost_d)

        self._live_sector_drift_map = new_sec_map
        self._live_hot_concepts = hot_concepts
        bull_list.sort(key=lambda x: x.wind_score, reverse=True)
        bear_list.sort(key=lambda x: x.wind_score)

        phase = get_cn_market_status()
        top_b = bull_list[0].sector if bull_list else (hot_concepts[0] if hot_concepts else "均衡轮动")
        summary = (
            f"实盘风口同步({phase} {now_cn_str()})：大盘综合 {comp_chg:+.2f}% / 涨停 {lu_cnt} 家 / 跌停 {ld_cnt} 家(连板高度 {max_stk})，"
            f"状态「{regime}」，领涨风口「{top_b}」；"
            f"拟真盘风口映射={'开启' if self.mirror_live_wind else '关闭'}，影子跟踪={'开启' if self.live_shadow_enabled else '关闭'}。"
        )
        res = LiveMarketWindResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_phase=phase,
            mirror_live_wind=self.mirror_live_wind,
            live_shadow_enabled=self.live_shadow_enabled,
            shadow_strength=self.live_shadow_strength,
            index_composite_chg_pct=comp_chg,
            live_limit_up_count=lu_cnt,
            live_limit_down_count=ld_cnt,
            live_max_streak=max_stk,
            market_wind_regime=regime,  # type: ignore[arg-type]
            market_drift_bias_bps=round(mkt_drift * 10_000.0, 3),
            hot_concepts=hot_concepts,
            top_bull_sectors=bull_list[:8],
            top_bear_sectors=bear_list[:8],
            summary=summary,
        )
        self._live_wind_snapshot = res
        return res

    def get_live_market_wind(self) -> LiveMarketWindResponse:
        # Overlay latest live breadth / streak ladder counts if wind snapshot predated breadth hydration
        br_c = self._breadth_cache[1]
        sl_c = self._streak_ladder_cache[1]
        ov_lu = int(getattr(br_c, "limit_up_count", 0) or getattr(sl_c, "sealed_limit_up_count", 0) or 0)
        ov_ld = int(getattr(br_c, "limit_down_count", 0) or getattr(sl_c, "limit_down_count", 0) or 0)
        ov_stk = int(getattr(br_c, "max_streak", 0) or getattr(sl_c, "max_streak", 0) or 0)
        if self._live_wind_snapshot is not None:
            upd: dict[str, Any] = {
                "mirror_live_wind": self.mirror_live_wind,
                "live_shadow_enabled": self.live_shadow_enabled,
                "shadow_strength": self.live_shadow_strength,
            }
            if self._live_wind_snapshot.live_limit_up_count == 0 and ov_lu > 0:
                upd["live_limit_up_count"] = ov_lu
            if self._live_wind_snapshot.live_limit_down_count == 0 and ov_ld > 0:
                upd["live_limit_down_count"] = ov_ld
            if self._live_wind_snapshot.live_max_streak == 0 and ov_stk > 0:
                upd["live_max_streak"] = ov_stk
            return self._live_wind_snapshot.model_copy(update=upd)
        idx_chgs = [float(v.get("change_pct", 0.0)) for v in self.indices.values() if float(v.get("last_price", 0.0)) > 0]
        comp_chg = round(sum(idx_chgs) / len(idx_chgs), 2) if idx_chgs else 0.0
        return LiveMarketWindResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_phase=get_cn_market_status(),
            mirror_live_wind=self.mirror_live_wind,
            live_shadow_enabled=self.live_shadow_enabled,
            shadow_strength=self.live_shadow_strength,
            index_composite_chg_pct=comp_chg,
            live_limit_up_count=ov_lu,
            live_limit_down_count=ov_ld,
            live_max_streak=ov_stk,
            market_drift_bias_bps=round(self._live_market_drift_bias * 10_000.0, 3),
            hot_concepts=list(self._live_hot_concepts),
            summary=f"实时风口映射已就绪（大盘综合 {comp_chg:+.2f}% / 涨停 {ov_lu} / 跌停 {ov_ld}，调用 POST /api/v1/sim/sync-live-wind 可立即全量刷新）。",
        )

    async def get_live_orderbook_radar_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = True,
        source_mode: str = "LIVE",
    ) -> LiveOrderbookRadarResponse:
        """
        Real-Time Cross-Market L5 Whale Wall & Orderbook Imbalance Forensics Scanner:
        Scans real LIVE exchange 5-level books (or SIM books) for whale support walls, resistance walls,
        limit-up seal strength, microprice skew & top bull/bear imbalances!
        """
        mode_u = "SIM" if str(source_mode).upper() == "SIM" else "LIVE"
        syms: list[str] = []
        raw_orb = symbols if symbols else [s for s in self.watchlist if not is_market_index_symbol(s)]
        for raw in raw_orb[:25]:
            try:
                m = await self.ensure_symbol(raw)
                if not symbols and is_market_index_symbol(m.symbol, m.name):
                    continue
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        if mode_u == "LIVE" and refresh_live and syms:
            try:
                qmap = await self.feed.fetch_quotes_batch(syms)
                for s, q in qmap.items():
                    if s in self.live_engines:
                        self.live_engines[s].on_quote(q)
            except Exception:
                pass

        items: list[LiveOrderbookRadarItem] = []
        for s in syms:
            sim = self.sim_engines[s]
            tier = sim._cap_tier()
            if mode_u == "LIVE" and s in self.live_engines and self.live_engines[s].last_quote is not None:
                live = self.live_engines[s]
                snap = live.snapshot()
                vr = float(live.last_quote.volume_ratio or 1.0)
            else:
                snap = sim.snapshot()
                vr = float(sim._live_volume_ratio or 1.0)
            items.append(analyze_orderbook_radar_item(snap, cap_tier=tier, name=self.metas[s].name, volume_ratio=vr))

        items.sort(key=lambda x: abs(x.anomaly_score), reverse=True)
        bulls = sorted([x for x in items if x.anomaly_score > 10.0], key=lambda x: x.anomaly_score, reverse=True)[:8]
        bears = sorted([x for x in items if x.anomaly_score < -10.0], key=lambda x: x.anomaly_score)[:8]
        top_desc = f"最强买盘：{bulls[0].name}({bulls[0].signal_tag} OBI={bulls[0].obi_l5:+.2f})" if bulls else "暂无显著强托标的"
        bear_desc = f"最重卖压：{bears[0].name}({bears[0].signal_tag} OBI={bears[0].obi_l5:+.2f})" if bears else "暂无显著重压标的"
        return LiveOrderbookRadarResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            source_mode=mode_u,
            scanned_count=len(items),
            top_bull_imbalance=bulls,
            top_bear_imbalance=bears,
            all_items=items,
            summary=f"[{mode_u}五档异动雷达 {now_cn_str()}] 扫描 {len(items)} 只标的；{top_desc}；{bear_desc}。",
        )

    async def get_impact_curve_async(
        self,
        raw_symbol: str,
        source_mode: str = "AUTO",
        notionals_rmb: Optional[list[float]] = None,
    ) -> ImpactCurveResponse:
        """
        Single-Stock Multi-Notional L2 Market-Impact & Kyle's Lambda Curve Profiler (¥5万..¥1000万):
        Sweeps current LIVE or SIM orderbook non-destructively to output slippage elasticity & 50bp capital capacity!
        """
        meta = await self.ensure_symbol(raw_symbol)
        sym = meta.symbol
        sim = self.sim_engines[sym]
        mode_u = str(source_mode).upper()
        if mode_u == "AUTO":
            mode_u = "LIVE" if self.mode == MarketMode.LIVE else "SIM"

        if mode_u == "LIVE" and sym in self.live_engines:
            live = self.live_engines[sym]
            if live.last_quote is None:
                try:
                    qmap = await self.feed.fetch_quotes_batch([sym])
                    if sym in qmap:
                        live.on_quote(qmap[sym])
                except Exception:
                    pass
            if live.last_quote is not None:
                book = live
                snap = live.snapshot()
            else:
                mode_u = "SIM"
                book = sim.book
                snap = sim.snapshot()
        else:
            mode_u = "SIM"
            book = sim.book
            snap = sim.snapshot()

        adv20 = sim._adv_20d_rmb if sim._adv_20d_rmb > 0 else sim._effective_daily_turnover_rmb()
        return compute_impact_curve(
            meta=meta,
            book=book,
            snap=snap,
            cap_tier=sim._cap_tier(),
            source_mode=mode_u,
            adv_20d_rmb=adv20,
            notionals_rmb=notionals_rmb,
        )

    def _record_fidelity_point(self, report: LiveCalibrationReportResponse) -> None:
        wind = self._live_wind_snapshot
        self._fidelity_history.append(
            FidelityHistoryPoint(
                timestamp=report.timestamp,
                cst_time=report.cst_time,
                market_phase=report.market_phase,
                calibrated_count=report.calibrated_count,
                continuous_book_samples=report.continuous_book_samples,
                avg_depth_fidelity_pct=report.avg_depth_fidelity_pct,
                avg_tpm_fidelity_pct=report.avg_tpm_fidelity_pct,
                market_wind_regime=wind.market_wind_regime if wind else "ROTATION",
                live_limit_up_count=wind.live_limit_up_count if wind else 0,
                live_broken_rate_pct=round(self._live_broken_board_rate_pct, 1),
            )
        )

    def get_sim_fidelity_history(self) -> FidelityHistoryResponse:
        pts = list(self._fidelity_history)
        if not pts:
            # Seed an initial instant sample so operators always see current live-vs-sim fidelity state
            self._record_fidelity_point(self.get_live_calibration_report())
            pts = list(self._fidelity_history)
        latest = pts[-1]
        avg_d = round(sum(p.avg_depth_fidelity_pct for p in pts) / len(pts), 1)
        summary = (
            f"盘中拟真拟合度监控（累计 {len(pts)} 次标定）：最新五档深度拟合度 {latest.avg_depth_fidelity_pct:.1f}% "
            f"（时段均值 {avg_d:.1f}%），逐笔频率拟合度 {latest.avg_tpm_fidelity_pct:.1f}%，实盘炸板率 {self._live_broken_board_rate_pct:.1f}%。"
        )
        return FidelityHistoryResponse(
            timestamp=time.time(),
            samples_count=len(pts),
            latest_depth_fidelity_pct=latest.avg_depth_fidelity_pct,
            avg_session_depth_fidelity_pct=avg_d,
            latest_tpm_fidelity_pct=latest.avg_tpm_fidelity_pct,
            live_broken_rate_pct=round(self._live_broken_board_rate_pct, 1),
            points=pts,
            summary=summary,
        )

    async def get_streak_ladder_async(self, force_refresh: bool = False) -> StreakLadderResponse:
        """
        Real-Time A-Share Limit-Up Streak Ladder & Broken-Board Ecology Engine (实盘连板梯队与炸板率生态):
        Also feeds live broken-board rate directly into every SimStockEngine's board-break bias when mirroring live wind!
        """
        ts, cached = self._streak_ladder_cache
        if not force_refresh and cached is not None and (time.time() - ts) < 30.0:
            return cached
        res = await self.feed.fetch_streak_ladder()
        self._streak_ladder_cache = (time.time(), res)
        if (res.sealed_limit_up_count + res.broken_board_count) > 0:
            self._live_broken_board_rate_pct = res.broken_board_rate_pct
            if self.mirror_live_wind:
                # 25% broken rate -> 1.0x baseline; 45% -> 1.6x elevated divergence; 10% -> 0.70x tight seal!
                bias = max(0.65, min(1.85, 0.50 + (res.broken_board_rate_pct / 50.0)))
                for sim in self.sim_engines.values():
                    sim._live_broken_rate_bias = round(bias, 3)
        return res

    async def sync_live_intraday_async(
        self,
        req: Optional[SyncLiveIntradayRequest] = None,
    ) -> SyncLiveIntradayResponse:
        """
        Real-Time Live Intraday Minute-Curve Synchronizer ("抄今日实盘分时走势进拟真盘"):
        Fetches today's real 09:30 -> NOW minute-by-minute price/VWAP/volume bars via dual-source feed
        (Tencent ifzq.gtimg.cn + EastMoney trends2) and mirrors them seamlessly into idle SimStockEngines!
        """
        r = req or SyncLiveIntradayRequest()
        target_syms: list[str] = []
        for raw in (r.symbols or self.watchlist)[:25]:
            try:
                m = await self.ensure_symbol(raw)
                if m.symbol not in target_syms:
                    target_syms.append(m.symbol)
            except Exception:
                continue

        sem = asyncio.Semaphore(6)
        synced_syms: list[str] = []
        skipped_active = 0
        bar_counts: list[int] = []

        async def _sync_one(sym: str) -> None:
            nonlocal skipped_active
            has_act = self._symbol_has_user_activity(sym)
            if r.skip_user_active and has_act:
                skipped_active += 1
                return
            async with sem:
                try:
                    pts = await self.feed.fetch_intraday(sym)
                    if not pts:
                        return
                    if sym in self.live_engines:
                        self.live_engines[sym].intraday = list(pts)
                    sim = self.sim_engines.get(sym)
                    if sim is not None:
                        sim.apply_live_stylized_facts(pts)
                    if sim is not None and sim.sync_live_intraday_curve(pts, has_user_activity=(r.skip_user_active and has_act)):
                        synced_syms.append(sym)
                        bar_counts.append(len(pts))
                except Exception:
                    pass

        await asyncio.gather(*(_sync_one(s) for s in target_syms), return_exceptions=True)
        avg_bars = round(sum(bar_counts) / len(bar_counts), 1) if bar_counts else 0.0
        summary = (
            f"今日实盘分时同步完成({now_cn_str()})：成功将 {len(synced_syms)} 只标的的实盘 09:30~此刻 分时走势"
            f"（平均 {avg_bars:.0f} 根1分钟柱）无损注入拟真盘，跳过用户活跃标的 {skipped_active} 只。"
        )
        return SyncLiveIntradayResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            synced_count=len(synced_syms),
            skipped_active_count=skipped_active,
            avg_minute_bars=avg_bars,
            synced_symbols=synced_syms,
            summary=summary,
        )

    async def get_orb_scanner_async(
        self,
        symbols: Optional[list[str]] = None,
        source_mode: str = "LIVE",
        refresh_live: bool = True,
    ) -> OrbScannerResponse:
        """
        Intraday Opening-Range Breakout (ORB 15m/30m) & VWAP-Reclaim Strength Scanner across watchlist!
        """
        mode_u = "SIM" if str(source_mode).upper() == "SIM" else "LIVE"
        syms: list[str] = []
        raw_orb = symbols if symbols else [s for s in self.watchlist if not is_market_index_symbol(s)]
        for raw in raw_orb[:25]:
            try:
                m = await self.ensure_symbol(raw)
                if not symbols and is_market_index_symbol(m.symbol, m.name):
                    continue
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        if mode_u == "LIVE" and refresh_live and syms:
            sem = asyncio.Semaphore(6)

            async def _fetch_int(s: str) -> None:
                async with sem:
                    try:
                        pts = await self.feed.fetch_intraday(s)
                        if pts and s in self.live_engines:
                            self.live_engines[s].intraday = list(pts)
                    except Exception:
                        pass

            await asyncio.gather(*(_fetch_int(s) for s in syms), return_exceptions=True)

        items: list[OrbScannerItem] = []
        for s in syms:
            meta = self.metas[s]
            sim = self.sim_engines[s]
            tier = sim._cap_tier()
            if mode_u == "LIVE" and s in self.live_engines and self.live_engines[s].intraday:
                pts = self.live_engines[s].intraday
                lp = (self.live_engines[s].last_quote.last_price if self.live_engines[s].last_quote else pts[-1].price)
                use_mode = "LIVE"
            else:
                pts = sim.intraday
                lp = from_cents(sim.last_price_cents)
                use_mode = "SIM"
            items.append(compute_orb_vwap_item(meta, pts, cap_tier=tier, source_mode=use_mode, last_price=lp))

        items.sort(key=lambda x: x.intraday_strength_score, reverse=True)
        leaders = [x for x in items if x.intraday_strength_score >= 25.0][:8]
        laggards = sorted([x for x in items if x.intraday_strength_score <= -25.0], key=lambda x: x.intraday_strength_score)[:8]
        top_s = f"最强分时突破：{leaders[0].name}({leaders[0].orb_state} / 站上均价{leaders[0].above_vwap_bar_pct:.0f}%)" if leaders else "暂无强势突破标的"
        weak_s = f"最弱分时破位：{laggards[0].name}({laggards[0].orb_state})" if laggards else "暂无显著破位标的"
        return OrbScannerResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            source_mode=mode_u,
            scanned_count=len(items),
            breakout_leaders=leaders,
            breakdown_laggards=laggards,
            all_items=items,
            summary=f"[{mode_u}开盘区间ORB与均价线扫描 {now_cn_str()}] 扫描 {len(items)} 只标的；{top_s}；{weak_s}。",
        )

    async def compute_smart_order_size_async(self, req: SmartOrderSizeRequest) -> SmartOrderSizeResponse:
        """
        Liquidity-Aware Smart Order Sizing Calculator (风险预算 + 资金/T+1 + 实时L2滑点与深度四重约束):
        Binary-searches the actual SIM or LIVE orderbook so oversized clips never accidentally smash thin small-caps!
        """
        meta = await self.ensure_symbol(req.symbol)
        sym = meta.symbol
        sim = self.sim_engines[sym]
        mode_u = str(req.source_mode).upper()
        if mode_u == "AUTO":
            mode_u = "LIVE" if self.mode == MarketMode.LIVE else "SIM"
        if mode_u == "LIVE" and sym in self.live_engines:
            live = self.live_engines[sym]
            if live.last_quote is None:
                try:
                    qmap = await self.feed.fetch_quotes_batch([sym])
                    if sym in qmap:
                        live.on_quote(qmap[sym])
                except Exception:
                    pass
            if live.last_quote is not None:
                book = live
                snap = live.snapshot()
            else:
                mode_u = "SIM"
                book = sim.book
                snap = sim.snapshot()
        else:
            mode_u = "SIM"
            book = sim.book
            snap = sim.snapshot()

        acct_snap = self.get_account_snapshot()
        pos = self.account.positions.get(sym)
        avail_sell = pos.available_qty(self.account.t_plus_1_enabled) if pos else 0
        eff_cash = acct_snap.available_cash
        margin_applied = False
        extra_warnings: list[str] = []
        is_st_stock = meta.board == "ST" or "ST" in meta.name.upper()
        if req.use_margin and req.side == Side.BUY:
            if not self.account.margin_enabled:
                extra_warnings.append("两融账户尚未开通，本次智能算仓已按自有现金口径测算。")
            elif is_st_stock:
                extra_warnings.append(f"监管规定 ST/*ST 标的（{meta.name}）禁止融资买入，已自动切回自有现金口径测算。")
            elif acct_snap.margin_buying_power > 0:
                eff_cash = acct_snap.available_cash + acct_snap.margin_buying_power
                margin_applied = True
        return compute_smart_order_size(
            meta=meta,
            book=book,
            snap=snap,
            cap_tier=sim._cap_tier(),
            source_mode=mode_u,
            account_equity_rmb=acct_snap.total_equity,
            available_cash_rmb=eff_cash,
            available_sell_qty=avail_sell,
            req=req,
            margin_applied=margin_applied,
            extra_warnings=extra_warnings,
        )

    def get_execution_quality(self) -> ExecutionQualityResponse:
        """Account-wide execution quality score, Maker/Taker ratio & slippage attribution by cap-tier and order-type."""
        tier_map = {sym: sim._cap_tier() for sym, sim in self.sim_engines.items()}
        return compute_execution_quality(self.account, tier_map)

    async def get_stylized_facts_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = True,
    ) -> StylizedFactsResponse:
        """
        SIM-vs-LIVE 1-minute return stylized-facts fidelity (1分钟收益率典型事实 实盘对照):
        sigma, fat tails (excess kurtosis), volatility clustering (|r| ACF), bid-ask bounce (lag-1 ACF),
        jump frequency, zero-return share (tick discreteness) and volume/|return| link.
        With `refresh_live=True` it fetches today's real minute bars and re-parameterises each SIM
        fair-value process (target sigma, Student-t tails, vol persistence, jump rate) non-destructively.
        """
        from backend.engine.stylized_facts import (
            compute_return_facts,
            compute_sign_persistence,
            effective_deseasonalization_mult,
            stylized_fidelity_score,
        )

        syms: list[str] = []
        raw_orb = symbols if symbols else [s for s in self.watchlist if not is_market_index_symbol(s)]
        for raw in raw_orb[:25]:
            try:
                m = await self.ensure_symbol(raw)
                if not symbols and is_market_index_symbol(m.symbol, m.name):
                    continue
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        refreshed = False
        if refresh_live and syms:
            sem = asyncio.Semaphore(6)

            async def _one(s: str) -> None:
                nonlocal refreshed
                async with sem:
                    try:
                        pts = await self.feed.fetch_intraday(s)
                        if pts:
                            if s in self.live_engines:
                                self.live_engines[s].intraday = list(pts)
                            sim_e = self.sim_engines.get(s)
                            if sim_e is not None and sim_e.apply_live_stylized_facts(pts):
                                refreshed = True
                    except Exception:
                        pass

            await asyncio.gather(*(_one(s) for s in syms), return_exceptions=True)

        def _snap(f: dict[str, float]) -> ReturnFactsSnapshot:
            d = dict(f or {})
            d["n_minutes"] = int(d.get("n_minutes", 0))
            return ReturnFactsSnapshot(**{k: v for k, v in d.items() if k in ReturnFactsSnapshot.model_fields})

        items: list[StylizedFactsItem] = []
        for s in syms:
            sim = self.sim_engines.get(s)
            if sim is None:
                continue
            live_f = dict(sim._live_facts)
            if live_f.get("n_minutes", 0) < 20:
                cached_1m = self._kline_cache.get((s, "1m"))
                if cached_1m and len(cached_1m) >= 20:
                    fb_pts = [
                        IntradayPoint(
                            time_str=str(b.time)[-5:],
                            price=float(b.close),
                            avg_price=float(b.close),
                            volume_lots=int(b.volume_lots),
                            turnover=float(b.turnover),
                        )
                        for b in cached_1m[-240:]
                    ]
                    if sim.apply_live_stylized_facts(fb_pts):
                        live_f = dict(sim._live_facts)
            sim_f = sim.get_sim_return_facts()
            # Compute partial-day RMS intraday volatility multiplier vs exact full-session RMS baseline
            uvols = list(sim._sim_min_uvols)
            if uvols:
                u_rms = math.sqrt(sum(u * u for u in uvols) / len(uvols))
                full_rms = sim._uvol_full_rms()
                uvol_ratio = max(0.60, min(2.85, u_rms / max(0.75, full_rms)))
            else:
                uvol_ratio = 1.0
            # Clock-aligned matched-window LIVE slice eliminates finite-sample Kendall bias when SIM has run < 160m
            # (aligns to SIM's actual generated clock window instead of blindly slicing 09:30 open auction print!)
            live_matched: Optional[dict[str, float]] = None
            n_sim_m = int(sim_f.get("n_minutes", 0) or 0)
            le = self.live_engines.get(s)
            if le and 8 <= n_sim_m < 160 and len(le.intraday) >= n_sim_m + 1:
                reg_le = [
                    p
                    for p in le.intraday
                    if not (p.time_str and len(p.time_str) >= 5 and (p.time_str[:5] < "09:30" or p.time_str[:5] > "15:00" or ("11:30" < p.time_str[:5] < "13:00")))
                ]
                sub_src = reg_le if len(reg_le) >= n_sim_m + 1 else le.intraday
                start_idx = 0
                if sim._sim_min_series and len(sub_src) > n_sim_m + 1:
                    sim_t0 = str(sim._sim_min_series[0][0])[:5]
                    for idx, pt in enumerate(sub_src):
                        if pt.time_str and str(pt.time_str)[:5] >= sim_t0:
                            cand = max(0, idx - 1)
                            if cand + n_sim_m + 1 <= len(sub_src):
                                start_idx = cand
                            break
                sub_pts = sub_src[start_idx : start_idx + n_sim_m + 1]
                live_matched = compute_return_facts([p.price for p in sub_pts], [p.volume_lots for p in sub_pts])
            score, parts = stylized_fidelity_score(sim_f, live_f, sim_uvol_mean=uvol_ratio, live_matched=live_matched)
            diag: list[str] = []
            if live_f.get("n_minutes", 0) < 20:
                diag.append("实盘分钟样本不足（盘前/刚开盘），暂以20日日线波动率作为目标")
            elif sim_f.get("n_minutes", 0) < 8:
                diag.append("拟真盘自生成分钟数据积累中")
            else:
                ls, ss = live_f.get("sigma_1m_bps", 0.0), sim_f.get("sigma_1m_bps", 0.0)
                tick_bps = max(float(live_f.get("tick_bps", 0.0) or 0.0), float(sim_f.get("tick_bps", 0.0) or 0.0))
                eff_u = effective_deseasonalization_mult(
                    uvol_ratio,
                    float(sim_f.get("n_minutes", 0) or 0),
                    float(live_f.get("n_minutes", 0) or 0),
                    tick_bps=tick_bps,
                )
                ss_eff = ss / eff_u
                if ls > 0 and ss_eff > ls * 1.35:
                    diag.append(f"拟真去季节化波动偏大（折算 {ss_eff:.1f}bp / 实测 {ss:.1f}bp vs 实盘全天 {ls:.1f}bp）")
                elif ls > 0 and ss_eff < ls * 0.7:
                    diag.append(f"拟真去季节化波动偏小（折算 {ss_eff:.1f}bp / 实测 {ss:.1f}bp vs 实盘全天 {ls:.1f}bp），走势过于平滑")
                if sim_f.get("acf1_ret", 0.0) > 0.15 and live_f.get("acf1_ret", 0.0) < 0.05:
                    diag.append("拟真分钟收益正自相关偏高（走势过顺）")
                if abs(sim_f.get("zero_ret_pct", 0.0) - live_f.get("zero_ret_pct", 0.0)) > 15:
                    diag.append(f"平盘分钟占比差异大（拟真 {sim_f.get('zero_ret_pct', 0):.0f}% vs 实盘 {live_f.get('zero_ret_pct', 0):.0f}%）")
                if not diag:
                    diag.append("分钟级统计特征与实盘吻合")
            sim_sign_acf1, sim_mean_run = compute_sign_persistence(list(sim._sim_trade_signs))
            book_ok = (len(sim.book.asks) > 0 and len(sim.book.bids) > 0) or (
                sim.last_price_cents >= sim.book.limit_up_cents or sim.last_price_cents <= sim.book.limit_down_cents
            ) or sim.ask_vacuum_sec > 0 or sim.bid_vacuum_sec > 0
            if not book_ok:
                diag.append("盘口出现单边或双边空档")
            items.append(
                StylizedFactsItem(
                    symbol=s,
                    name=self.metas[s].name,
                    cap_tier=sim._cap_tier(),
                    last_price=from_cents(sim.last_price_cents),
                    live=_snap(live_f),
                    sim=_snap(sim_f),
                    fidelity_score=score,
                    fidelity_breakdown=parts,
                    target_sigma_1m_bps=round(sim._target_sigma_1m_bps, 3),
                    target_source=sim._target_sigma_source,
                    vol_calib_mult=round(sim._vol_calib_mult, 4),
                    t_df=round(sim._t_df, 2),
                    vol_persist_1m=round(sim._vol_persist_1m, 4),
                    vol_of_vol=round(sim._vol_of_vol, 3),
                    jump_rate_per_min=round(sim._jump_rate_per_min, 4),
                    sim_jump_count=sim._jump_count,
                    sim_sign_acf1=sim_sign_acf1,
                    live_sign_acf1=round(sim._live_sign_acf1, 3),
                    sim_mean_sign_run=sim_mean_run,
                    book_health_ok=book_ok,
                    empty_book_steps=sim._empty_book_steps,
                    diagnosis="；".join(diag),
                )
            )
        scored = [it.fidelity_score for it in items if it.fidelity_score > 0]
        avg = round(sum(scored) / len(scored), 1) if scored else 0.0
        # Automatically refit cross-stock PCA correlation loadings whenever live intraday curves were refreshed
        if refreshed:
            self.fit_factor_model_from_live_intraday(syms)
        summary = (
            f"{now_cn_str()} 分钟级典型事实对照：{len(items)} 只标的，平均拟真度 {avg:.1f}/100"
            + ("（已用今日实盘分钟数据重新标定波动率/厚尾/波动聚集/跳跃参数）" if refreshed else "")
        )
        return StylizedFactsResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_session=get_cn_market_status(),
            refreshed_live=refreshed,
            symbols_count=len(items),
            avg_fidelity_score=avg,
            items=items,
            summary=summary,
        )

    # ---------- Multi-Factor Cross-Stock Co-Movement & Live PCA Correlation Engine ----------

    def _refresh_prior_factors(self) -> None:
        from backend.engine.correlation import prior_factor_loadings

        sectors = {s: m.sector for s, m in self.metas.items()}
        pl, psw = prior_factor_loadings(list(self.metas.keys()), sectors)
        for s, vec in pl.items():
            if s not in self._factor_loadings:
                self._factor_loadings[s] = vec
        for s, sw in psw.items():
            if s not in self._sector_factor_weights:
                self._sector_factor_weights[s] = sw

    def _draw_correlated_factor_shocks(
        self,
        update_sim_indices: bool = False,
    ) -> tuple[list[float], dict[str, float]]:
        """Draw 3 orthogonal market/style PCA factors + orthogonal per-sector factors, all N(0, 1)."""
        z_f = [self._sector_rng.gauss(0.0, 1.0) for _ in range(3)]
        z_sec: dict[str, float] = {}
        for m in self.metas.values():
            if m.sector not in z_sec:
                z_sec[m.sector] = self._sector_rng.gauss(0.0, 1.0)
        # Keep SIM-mode headline index ticker gently synchronized with the common market/growth factors
        if update_sim_indices and self.mode == MarketMode.SIM and not self._live_connected:
            idx_beta = {
                "sh000001": (0.00006, 0.00003),
                "sz399001": (0.00009, -0.00002),
                "sz399006": (0.00013, -0.00005),
                "sh000688": (0.00015, -0.00006),
                "sh000300": (0.00007, 0.00002),
                "bj899050": (0.00012, -0.00003),
            }
            for isym, info in self.indices.items():
                b1, b2 = idx_beta.get(isym, (0.00007, 0.0))
                lp = float(info.get("last_price", 0.0))
                pc = float(info.get("prev_close", 0.0))
                if lp > 0 and pc > 0:
                    ret = b1 * z_f[0] + b2 * z_f[1] + self._sector_rng.gauss(0.0, 0.00003)
                    new_p = round(max(pc * 0.90, min(pc * 1.10, lp * (1.0 + ret))), 2)
                    info["last_price"] = new_p
                    info["change"] = round(new_p - pc, 2)
                    info["change_pct"] = round(((new_p - pc) / pc) * 100.0, 2)
        return z_f, z_sec

    def _symbol_common_factor(
        self,
        sym: str,
        z_factors: list[float],
        z_sectors: dict[str, float],
    ) -> tuple[float, float]:
        """Compute variance-preserving `(common_z, common_r2)` for `sym` given current orthogonal factor draws."""
        if sym not in self._factor_loadings:
            self._refresh_prior_factors()
        l_vec = self._factor_loadings.get(sym, [0.35, 0.0, 0.0])
        sec = self.metas[sym].sector if sym in self.metas else "综合"
        sw = self._sector_factor_weights.get(sym, 0.35)
        cz = sum(l_vec[k] * z_factors[k] for k in range(min(len(l_vec), len(z_factors))))
        cz += sw * z_sectors.get(sec, 0.0)
        r2 = sum(x * x for x in l_vec) + sw * sw
        return cz, min(0.80, r2)

    def step_correlated_tick(
        self,
        symbols: Optional[list[str]] = None,
        dt_sec: float = 0.5,
    ) -> bool:
        """
        Advance all target SIM engines in lockstep under shared orthogonal market/style/sector factor shocks.
        Used by deterministic multi-stock co-movement evaluation and unit tests.
        """
        syms = [normalize_symbol(s) for s in (symbols or self.watchlist) if normalize_symbol(s) in self.sim_engines]
        if not syms:
            return False
        z_factors, z_sectors = self._draw_correlated_factor_shocks(update_sim_indices=False)
        contagion_map = self.compute_sector_contagion_map()
        live_mkt_bias = self._live_market_drift_bias if self.mirror_live_wind else 0.0
        any_fill = False
        for sym in syms:
            c_z, c_r2 = self._symbol_common_factor(sym, z_factors, z_sectors)
            c_drift, c_att, c_leader = contagion_map.get(sym, (0.0, 0.0, ""))
            sim = self.sim_engines[sym]
            fills = sim.step(
                dt_sec=dt_sec,
                sector_drift=live_mkt_bias + c_drift,
                sector_attention_boost=c_att,
                contagion_leader=c_leader,
                common_z=c_z,
                common_r2=c_r2,
            )
            if fills:
                self._settle_passive_fills(sym, fills)
                any_fill = True
        return any_fill

    def fit_factor_model_from_live_intraday(self, symbols: Optional[list[str]] = None) -> str:
        """Fit variance-preserving PCA + sector factor loadings from cached `live_engines[s].intraday` minute curves."""
        from backend.engine.correlation import align_minute_returns, fit_empirical_factor_model

        syms = [s for s in (symbols or self.watchlist) if s in self.metas]
        series: dict[str, list[tuple[str, float]]] = {}
        for s in syms:
            le = self.live_engines.get(s)
            if le and le.intraday:
                series[s] = [(pt.time_str, pt.price) for pt in le.intraday if pt.price > 0]
        ts, aligned = align_minute_returns(series, min_common=18)
        sectors = {s: self.metas[s].sector for s in self.metas}
        fitted = fit_empirical_factor_model(aligned, sectors, list(self.metas.keys()), n_factors=3)
        self._factor_source = str(fitted["source"])
        self._factor_loadings = dict(fitted["loadings"])
        self._sector_factor_weights = dict(fitted["sector_weights"])
        self._factor_explained_var = list(fitted["explained_var"])
        if fitted["corr_matrix"]:
            self._live_corr_matrix = dict(fitted["corr_matrix"])
            self._live_corr_aligned_mins = len(ts)
        return self._factor_source

    async def get_correlation_fidelity_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = True,
    ) -> CorrelationFidelityResponse:
        """
        Cross-Stock Intraday Correlation Matrix & Multi-Factor Co-Movement Fidelity Monitor
        (实盘 vs 拟真 跨股日内联动与跷跷板效应对照):
        1) Fetches today's real 1-minute intraday bars across target symbols (when `refresh_live=True`).
        2) Fits exact variance-preserving PCA (Market + A-Share Seesaw Style + Sector) factor loadings into SIM.
        3) Compares aligned LIVE vs SIM pairwise correlations (same-sector lockstep & cross-sector seesaw).
        """
        from backend.engine.correlation import (
            align_minute_returns,
            build_correlation_matrix,
            summarize_correlation_fidelity,
        )

        syms: list[str] = []
        for raw in (symbols or self.watchlist)[:20]:
            try:
                m = await self.ensure_symbol(raw)
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        if refresh_live and syms:
            sem = asyncio.Semaphore(6)

            async def _fetch_one(s: str) -> None:
                async with sem:
                    try:
                        pts = await self.feed.fetch_intraday(s)
                        if pts and s in self.live_engines:
                            self.live_engines[s].intraday = list(pts)
                    except Exception:
                        pass

            await asyncio.gather(*(_fetch_one(s) for s in syms), return_exceptions=True)

        self.fit_factor_model_from_live_intraday(syms)

        # Build aligned LIVE & SIM correlation matrices on target symbol subset
        live_series: dict[str, list[tuple[str, float]]] = {}
        sim_series: dict[str, list[tuple[str, float]]] = {}
        for s in syms:
            le = self.live_engines.get(s)
            if le and le.intraday:
                live_series[s] = [(pt.time_str, pt.price) for pt in le.intraday if pt.price > 0]
            se = self.sim_engines.get(s)
            if se and len(se._sim_min_series) >= 9:
                sim_series[s] = list(se._sim_min_series)
            elif se and len(se._prev_day_sim_min_series) >= 9:
                # Immediately after 切次日 (when today's new session has < 9 points / 8 returns), preserve prior session's
                # realized SIM correlation series instead of dropping to 0 aligned minutes (0.0/100)!
                sim_series[s] = list(se._prev_day_sim_min_series)

        live_ts, live_aligned = align_minute_returns(live_series, min_common=18)
        min_sim_syms = min(4, max(2, len(syms) // 2))
        if len(sim_series) >= min_sim_syms:
            sim_ts, sim_aligned = align_minute_returns(sim_series, min_common=8)
            if len(sim_aligned) < min_sim_syms:
                sim_ts, sim_aligned = [], {}
        else:
            sim_ts, sim_aligned = [], {}
        live_corr = build_correlation_matrix(live_aligned) if len(live_aligned) >= 2 else dict(self._live_corr_matrix)
        sim_corr = build_correlation_matrix(sim_aligned) if len(sim_aligned) >= min_sim_syms else {}
        sectors = {s: self.metas[s].sector for s in syms}

        stat = summarize_correlation_fidelity(
            syms,
            live_corr,
            sim_corr,
            sectors,
            aligned_minutes=len(sim_ts),
        )
        pair_rows = stat["pair_rows"]

        def _mk_pair(row: tuple[str, str, bool, float, float]) -> CorrelationPairItem:
            a, b, same, lc, sc = row
            return CorrelationPairItem(
                symbol_a=a,
                name_a=self.metas[a].name,
                symbol_b=b,
                name_b=self.metas[b].name,
                same_sector=same,
                live_corr=round(lc, 3),
                sim_corr=round(sc, 3),
                abs_diff=round(abs(sc - lc), 3),
            )

        top_pos = [_mk_pair(r) for r in pair_rows[:8]]
        top_neg = [_mk_pair(r) for r in sorted(pair_rows, key=lambda x: x[3])[:6]]

        load_items: list[FactorLoadingItem] = []
        for s in syms:
            lv = self._factor_loadings.get(s, [0.0, 0.0, 0.0])
            sw = self._sector_factor_weights.get(s, 0.0)
            r2 = round(min(0.85, sum(x * x for x in lv) + sw * sw), 3)
            load_items.append(
                FactorLoadingItem(
                    symbol=s,
                    name=self.metas[s].name,
                    sector=self.metas[s].sector,
                    pc1_loading=round(lv[0] if len(lv) > 0 else 0.0, 3),
                    pc2_loading=round(lv[1] if len(lv) > 1 else 0.0, 3),
                    pc3_loading=round(lv[2] if len(lv) > 2 else 0.0, 3),
                    sector_loading=round(sw, 3),
                    systematic_r2=r2,
                )
            )
        load_items.sort(key=lambda x: x.pc1_loading, reverse=True)

        summary = (
            f"[{self._factor_source}] {now_cn_str()} 跨股日内联动对照（{len(syms)}只标的，实盘对齐 {len(live_ts)} 分钟 / 拟真对齐 {len(sim_ts)} 分钟）："
            f"同板块均值 实盘 {stat['live_avg_same_sector_corr']:+.3f} vs 拟真 {stat['sim_avg_same_sector_corr']:+.3f}；"
            f"跨板块均值 实盘 {stat['live_avg_cross_sector_corr']:+.3f} vs 拟真 {stat['sim_avg_cross_sector_corr']:+.3f}；"
            f"矩阵 MAE={stat['matrix_mae']:.3f}，联动拟真度 {stat['fidelity_score']:.1f}/100。"
        )
        return CorrelationFidelityResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_session=get_cn_market_status(),
            factor_source=self._factor_source,  # type: ignore[arg-type]
            aligned_live_minutes=len(live_ts),
            aligned_sim_minutes=len(sim_ts),
            symbols_count=len(syms),
            explained_var_ratios=list(self._factor_explained_var),
            live_avg_same_sector_corr=stat["live_avg_same_sector_corr"],
            sim_avg_same_sector_corr=stat["sim_avg_same_sector_corr"],
            live_avg_cross_sector_corr=stat["live_avg_cross_sector_corr"],
            sim_avg_cross_sector_corr=stat["sim_avg_cross_sector_corr"],
            matrix_mae=stat["matrix_mae"],
            fidelity_score=stat["fidelity_score"],
            top_positive_pairs=top_pos,
            top_seesaw_pairs=top_neg,
            factor_loadings=load_items,
            summary=summary,
        )

    async def get_intraday_regime_profile_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = True,
    ) -> IntradayRegimeProfileResponse:
        """
        Full-Day A-Share Intraday Session-Regime Comparator (早盘/午盘/尾盘两点半 量-波解耦 U 型曲线 + 午休跳空实盘对照):
        Measures LIVE vs SIM 6-bucket intraday volume & volatility curves and 11:30->13:00 lunch-break repricing gaps!
        """
        from backend.engine.rules import intraday_book_regime
        from backend.engine.stylized_facts import INTRADAY_REGIME_BUCKETS, compute_intraday_regime_profile

        syms: list[str] = []
        for raw in (symbols or self.watchlist)[:15]:
            try:
                m = await self.ensure_symbol(raw)
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        if refresh_live and syms:
            sem = asyncio.Semaphore(6)

            async def _fetch_one(s: str) -> None:
                async with sem:
                    try:
                        pts = await self.feed.fetch_intraday(s)
                        if pts:
                            if s in self.live_engines:
                                self.live_engines[s].intraday = list(pts)
                            if s in self.sim_engines:
                                self.sim_engines[s]._calibrate_empirical_intraday_curve(pts)
                    except Exception:
                        pass

            await asyncio.gather(*(_fetch_one(s) for s in syms), return_exceptions=True)

        b_names = [b[0] for b in INTRADAY_REGIME_BUCKETS]
        live_v: dict[str, list[float]] = {k: [] for k in b_names}
        live_s: dict[str, list[float]] = {k: [] for k in b_names}
        live_c: dict[str, int] = {k: 0 for k in b_names}
        sim_v: dict[str, list[float]] = {k: [] for k in b_names}
        sim_s: dict[str, list[float]] = {k: [] for k in b_names}
        sim_c: dict[str, int] = {k: 0 for k in b_names}
        live_gaps: list[float] = []
        sim_gaps: list[float] = []

        for s in syms:
            le = self.live_engines.get(s)
            seen_live_buckets: set[str] = set()
            if le and le.intraday:
                lp = compute_intraday_regime_profile([(p.time_str, p.price, p.volume_lots) for p in le.intraday])
                # Only record real lunch-break gap once afternoon (>=13:00, >121 bars) has actually opened!
                if float(lp["lunch_gap_bps"]) >= 0 and int(lp["total_bars"]) >= 122:  # type: ignore[arg-type]
                    live_gaps.append(float(lp["lunch_gap_bps"]))  # type: ignore[arg-type]
                for row in lp["buckets"]:  # type: ignore[union-attr]
                    bn = str(row["bucket"])  # type: ignore[index]
                    if int(row["bars"]) > 0:  # type: ignore[index]
                        seen_live_buckets.add(bn)
                        live_c[bn] += int(row["bars"])  # type: ignore[index]
                        if float(row["volume_mult"]) > 0:  # type: ignore[index]
                            live_v[bn].append(float(row["volume_mult"]))  # type: ignore[index]
                        if float(row["volatility_mult"]) > 0:  # type: ignore[index]
                            live_s[bn].append(float(row["volatility_mult"]))  # type: ignore[index]

            # During morning / 11:30-13:00 lunch break (before live afternoon bars arrive), supplement missing
            # afternoon real-exchange buckets & real lunch-reopening gap from the most recent complete trading day
            # already cached in `_kline_cache[(s, "1m")]` so SIM afternoon buckets always have real exchange benchmarks!
            if len(seen_live_buckets) < len(b_names):
                cached_1m = self._kline_cache.get((s, "1m"))
                if cached_1m and cached_1m[1]:
                    by_day: dict[str, list[tuple[str, float, float]]] = {}
                    for b1 in cached_1m[1]:
                        ts_s = str(b1.time or "")
                        if len(ts_s) >= 16:
                            d_key = ts_s[:10]
                            hhmm = ts_s[11:16]
                            by_day.setdefault(d_key, []).append((hhmm, float(b1.close), float(b1.volume_lots)))
                    for d_key in sorted(by_day.keys(), reverse=True):
                        day_pts = by_day[d_key]
                        if len(day_pts) >= 180:
                            pp = compute_intraday_regime_profile(day_pts)
                            if not live_gaps and float(pp["lunch_gap_bps"]) > 0:  # type: ignore[arg-type]
                                live_gaps.append(float(pp["lunch_gap_bps"]))  # type: ignore[arg-type]
                            for row in pp["buckets"]:  # type: ignore[union-attr]
                                bn = str(row["bucket"])  # type: ignore[index]
                                if bn not in seen_live_buckets and int(row["bars"]) > 0:  # type: ignore[index]
                                    seen_live_buckets.add(bn)
                                    live_c[bn] += int(row["bars"])  # type: ignore[index]
                                    if float(row["volume_mult"]) > 0:  # type: ignore[index]
                                        live_v[bn].append(float(row["volume_mult"]))  # type: ignore[index]
                                    if float(row["volatility_mult"]) > 0:  # type: ignore[index]
                                        live_s[bn].append(float(row["volatility_mult"]))  # type: ignore[index]
                            break

            se = self.sim_engines.get(s)
            if se:
                if se._lunch_reopen_count > 0:
                    sim_gaps.append(se._last_lunch_gap_bps)
                if len(se._sim_regime_bars) >= 3:
                    src_pts = list(se._sim_regime_bars)
                elif len(se._prev_day_sim_regime_bars) >= 10:
                    src_pts = list(se._prev_day_sim_regime_bars)
                else:
                    src_pts = [
                        (p.time_str, p.price, float(p.volume_lots))
                        for p in (le.intraday if (le and le.intraday) else se.intraday)
                    ]
                if src_pts:
                    sp = compute_intraday_regime_profile(src_pts)
                    if se._lunch_reopen_count == 0 and int(sp["total_bars"]) >= 120:  # type: ignore[arg-type]
                        sim_gaps.append(float(sp["lunch_gap_bps"]))  # type: ignore[arg-type]
                    for row in sp["buckets"]:  # type: ignore[union-attr]
                        bn = str(row["bucket"])  # type: ignore[index]
                        if int(row["bars"]) > 0:  # type: ignore[index]
                            sim_c[bn] += int(row["bars"])  # type: ignore[index]
                            if float(row["volume_mult"]) > 0:  # type: ignore[index]
                                sim_v[bn].append(float(row["volume_mult"]))  # type: ignore[index]
                            if float(row["volatility_mult"]) > 0:  # type: ignore[index]
                                sim_s[bn].append(float(row["volatility_mult"]))  # type: ignore[index]

        from backend.engine.rules import intraday_volatility_profile_mult, intraday_volume_profile_mult

        # If live market has not yet reached a SIM-populated afternoon bucket (e.g. 11:30-13:00 lunch break
        # before 13:00 opens, and prior-day 1m cache hasn't hydrated yet), fill only that unreached bucket's
        # benchmark from the empirical Chinese A-share U-curve so regime fidelity never collapses to 0.0!
        for label_b, lo_m, hi_m in INTRADAY_REGIME_BUCKETS:
            if sim_c[label_b] > 0 and live_c[label_b] == 0:
                mid_m = (lo_m + hi_m) // 2
                hh_b, mm_b = mid_m // 60, mid_m % 60
                live_v[label_b].append(round(intraday_volume_profile_mult(hh_b, mm_b), 3))
                live_s[label_b].append(round(intraday_volatility_profile_mult(hh_b, mm_b), 3))

        buckets_out: list[IntradayRegimeBucketComparison] = []
        active_v_pairs: list[tuple[float, float]] = []
        active_s_pairs: list[tuple[float, float]] = []
        # Require >= 5 average SIM bars per stock once a mature bucket exists, or >= 3 average bars/stock
        # once any bucket has >= 3 bars/stock, so newly entered 1-2 bar buckets crossing 09:45/10:30/13:15
        # NEVER inject high-variance 2-bar sampling spikes into volume/volatility curve MAE!
        min_bucket_bars = max(4, len(syms) * 5)
        min_warm_bars = max(3, len(syms) * 3)
        has_mature_bucket = any(sim_c[bn] >= min_bucket_bars for bn in b_names)
        has_warm_bucket = any(sim_c[bn] >= min_warm_bars for bn in b_names)
        for bn in b_names:
            lv = round(sum(live_v[bn]) / len(live_v[bn]), 3) if live_v[bn] else 0.0
            sv = round(sum(sim_v[bn]) / len(sim_v[bn]), 3) if sim_v[bn] else 0.0
            ls = round(sum(live_s[bn]) / len(live_s[bn]), 3) if live_s[bn] else 0.0
            ss = round(sum(sim_s[bn]) / len(sim_s[bn]), 3) if sim_s[bn] else 0.0
            bucket_eligible = (
                (sim_c[bn] >= min_bucket_bars)
                if has_mature_bucket
                else ((sim_c[bn] >= min_warm_bars) if has_warm_bucket else (sim_c[bn] > 0))
            )
            if lv > 0 and sv > 0 and bucket_eligible:
                active_v_pairs.append((lv, sv))
            if ls > 0 and ss > 0 and bucket_eligible:
                active_s_pairs.append((ls, ss))
            buckets_out.append(
                IntradayRegimeBucketComparison(
                    bucket=bn,
                    live_volume_mult=lv,
                    sim_volume_mult=sv,
                    live_volatility_mult=ls,
                    sim_volatility_mult=ss,
                    live_bars=live_c[bn],
                    sim_bars=sim_c[bn],
                )
            )

        # Apples-to-apples partial-day window normalization: when SIM has only progressed through K < 6 buckets
        # (e.g., morning session only), normalize both LIVE and SIM multipliers over the SAME elapsed K buckets
        # so full-day LIVE denominators don't artificially inflate MAE against morning-only SIM denominators!
        v_errs: list[float] = []
        if active_v_pairs:
            lv_m = sum(p[0] for p in active_v_pairs) / len(active_v_pairs)
            sv_m = sum(p[1] for p in active_v_pairs) / len(active_v_pairs)
            for lv, sv in active_v_pairs:
                v_errs.append(abs((sv / max(1e-6, sv_m)) - (lv / max(1e-6, lv_m))))
        s_errs: list[float] = []
        if active_s_pairs:
            ls_m = sum(p[0] for p in active_s_pairs) / len(active_s_pairs)
            ss_m = sum(p[1] for p in active_s_pairs) / len(active_s_pairs)
            for ls, ss in active_s_pairs:
                s_errs.append(abs((ss / max(1e-6, ss_m)) - (ls / max(1e-6, ls_m))))

        v_mae = round(sum(v_errs) / len(v_errs), 3) if v_errs else 0.0
        s_mae = round(sum(s_errs) / len(s_errs), 3) if s_errs else 0.0
        if v_errs or s_errs:
            v_sc = max(0.0, 1.0 - v_mae / 0.85) if v_errs else 0.7
            s_sc = max(0.0, 1.0 - s_mae / 0.55) if s_errs else 0.7
            raw_sc = (0.50 * v_sc + 0.50 * s_sc) * 100.0
            # During early single-bucket warm-up (< 2 populated SIM buckets), blend conservatively with 82 prior
            # so a single self-normalized bucket doesn't produce an artificial 100.0 before multi-bucket shape is observed.
            n_cov = max(len(active_v_pairs), len(active_s_pairs))
            if n_cov < 2:
                raw_sc = 0.50 * raw_sc + 0.50 * 82.0
            score = round(raw_sc, 1)
        else:
            score = 0.0

        l_gap = round(sum(live_gaps) / len(live_gaps), 2) if live_gaps else 0.0
        s_gap = round(sum(sim_gaps) / len(sim_gaps), 2) if sim_gaps else 0.0
        act_sim = self.sim_engines.get(self.active_symbol)
        cur_reg = intraday_book_regime(act_sim.sim_clock.hour, act_sim.sim_clock.minute)[0] if act_sim else "NORMAL"
        summary = (
            f"{now_cn_str()} 全天分时段量-波 U 型曲线对照（{len(syms)}只标的，当前仿真时段 {cur_reg}）："
            f"量能曲线 MAE={v_mae:.3f}，波动曲线 MAE={s_mae:.3f}，午休跳空 实盘 {l_gap:.1f}bp vs 拟真 {s_gap:.1f}bp，"
            f"时段结构拟真度 {score:.1f}/100。"
        )
        return IntradayRegimeProfileResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_session=get_cn_market_status(),
            symbols_count=len(syms),
            current_sim_regime=cur_reg,
            live_mean_lunch_gap_bps=l_gap,
            sim_mean_lunch_gap_bps=s_gap,
            volume_curve_mae=v_mae,
            volatility_curve_mae=s_mae,
            regime_fidelity_score=score,
            buckets=buckets_out,
            summary=summary,
        )

    async def get_orderbook_fidelity_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = True,
    ) -> OrderbookFidelityResponse:
        """
        Real-Time Level-2 Orderbook Microstructure Fidelity Monitor (实盘 vs 拟真五档价差/厚度/坡度/OTR/OFI 诊断):
        Refreshes live Tencent 5-level snapshots and compares every watchlist symbol's L2 book geometry & OFI predictability.
        """
        from backend.engine.orderbook_fidelity import evaluate_orderbook_fidelity

        syms: list[str] = []
        for raw in (symbols or self.watchlist)[:20]:
            try:
                m = await self.ensure_symbol(raw)
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        if refresh_live and syms:
            try:
                qmap = await self.feed.fetch_quotes_batch(syms)
                for s, q in qmap.items():
                    if s in self.live_engines:
                        self.live_engines[s].on_quote(q)
            except Exception:
                pass

        items: list[OrderbookFidelityItem] = []
        for s in syms:
            sim = self.sim_engines.get(s)
            if sim is None:
                continue
            live = self.live_engines.get(s)
            live_snap = live.snapshot() if (live is not None and live.last_quote is not None) else None
            items.append(
                evaluate_orderbook_fidelity(
                    symbol=s,
                    name=self.metas[s].name,
                    cap_tier=sim._cap_tier(),
                    sim_snap=sim.snapshot(),
                    live_snap=live_snap,
                    telemetry=sim.get_l2_microstructure_telemetry(),
                )
            )

        n = len(items)
        live_cnt = sum(1 for x in items if x.has_live_continuous)
        avg_sc = round(sum(x.fidelity_score for x in items) / n, 1) if n else 0.0
        ofi_vals = [x.sim_ofi_return_corr for x in items if x.sim_ofi_samples >= 12]
        avg_ofi = round(sum(ofi_vals) / len(ofi_vals), 3) if ofi_vals else 0.0
        otr_vals = [x.sim_order_to_trade_ratio for x in items if x.sim_order_to_trade_ratio > 0]
        avg_otr = round(sum(otr_vals) / len(otr_vals), 2) if otr_vals else 0.0
        zero_empty_pct = round(sum(1 for x in items if x.sim_empty_book_steps == 0) / n * 100.0, 1) if n else 100.0
        summary = (
            f"{now_cn_str()} L2 盘口微结构拟真诊断（{n}只标的，实盘连续五档对照 {live_cnt}只）："
            f"综合评分 {avg_sc:.1f}/100，OFI→微价预测相关 {avg_ofi:+.3f}，平均报撤成比 OTR={avg_otr:.1f}x，"
            f"零异常空盘率 {zero_empty_pct:.1f}%。"
        )
        return OrderbookFidelityResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_session=get_cn_market_status(),
            symbols_count=n,
            live_compared_count=live_cnt,
            avg_fidelity_score=avg_sc,
            avg_ofi_return_corr=avg_ofi,
            avg_order_to_trade_ratio=avg_otr,
            zero_empty_books_pct=zero_empty_pct,
            items=items,
            summary=summary,
        )

    async def get_auction_state_async(self, raw_symbol: str) -> AuctionStateResponse:
        """Return live Call Auction virtual match state (09:15-09:20 spoof/pull, 09:24/14:59 ramp) & Price-Limit Magnet status."""
        meta = await self.ensure_symbol(raw_symbol)
        sym = meta.symbol
        sim = self.sim_engines[sym]
        snap = sim.snapshot()
        mag_zone, mag_dist, mag_inten = sim._price_limit_magnet_state()
        gap_pct = round(sim._opening_gap_target_pct() * 100.0, 2)
        if snap.call_auction and snap.call_auction.active:
            ca = snap.call_auction
            summary = (
                f"[{snap.sim_time_str} {ca.auction_stage_label}] {meta.name}({sym}) 虚拟匹配价 ¥{ca.ref_price:.2f} "
                f"({ca.indicative_change_pct:+.2f}%)，匹配 {ca.matched_volume_lots}手，未匹配 {ca.unmatched_volume_lots}手({ca.unmatched_side})，"
                f"报单放量系数 {ca.commitment_ramp_mult:.1f}x"
                f"{'（⚠️试盘假封单在场）' if ca.spoof_wall_active else ('（🎭09:19假单已闪撤）' if ca.spoof_pulled else '')}。"
            )
        else:
            mag_cn = (
                f"处于涨停磁吸区（距涨停 {mag_dist:.2f}%，磁吸强度 {abs(mag_inten)*100:.0f}%）"
                if mag_zone == "LIMIT_UP_MAGNET"
                else f"处于跌停磁吸区（距跌停 {mag_dist:.2f}%，磁吸强度 {abs(mag_inten)*100:.0f}%）"
                if mag_zone == "LIMIT_DOWN_MAGNET"
                else f"连续竞价常规区间（距涨跌停 {mag_dist:.2f}%）"
            )
            summary = f"[{snap.sim_time_str}] {meta.name}({sym}) ¥{snap.last_price:.2f}，{mag_cn}。"
        return AuctionStateResponse(
            timestamp=time.time(),
            symbol=sym,
            name=meta.name,
            sim_time_str=snap.sim_time_str,
            session_phase=snap.session_phase,
            can_cancel_now=snap.can_cancel_now,
            prev_close=snap.prev_close,
            last_price=snap.last_price,
            limit_up=snap.limit_up,
            limit_down=snap.limit_down,
            prev_day_board_outcome=sim.prev_day_board_outcome,
            opening_gap_target_pct=gap_pct,
            call_auction=snap.call_auction,
            magnet_zone=mag_zone,  # type: ignore[arg-type]
            magnet_distance_pct=mag_dist,
            magnet_intensity=round(abs(mag_inten), 4),
            summary=summary,
        )

    async def get_realism_scorecard_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = False,
    ) -> RealismScorecardResponse:
        """
        Unified Five-Pillar Chinese A-Share Realism Scorecard (全维度实盘拟真度总评分卡):
        Aggregates L2 Orderbook Microstructure, 1m Stylized Facts, Cross-Stock PCA Correlations,
        Intraday 6-Bucket Regime/Lunch-Gap U-Curves, and Exchange Integrity into one executive scorecard!
        """
        syms = [normalize_symbol(s) for s in (symbols or self.watchlist[:12])]
        ob_rep, sf_rep, tape_rep, corr_rep, reg_rep = await asyncio.gather(
            self.get_orderbook_fidelity_async(symbols=syms, refresh_live=refresh_live),
            self.get_stylized_facts_async(symbols=syms, refresh_live=refresh_live),
            self.get_tape_fidelity_async(symbols=syms, refresh_live=False),
            self.get_correlation_fidelity_async(symbols=syms, refresh_live=refresh_live),
            self.get_intraday_regime_profile_async(symbols=syms, refresh_live=refresh_live),
        )

        def _st(sc: float) -> str:
            if sc >= 85.0:
                return "EXCELLENT"
            if sc >= 70.0:
                return "GOOD"
            if sc >= 50.0:
                return "DRIFTING"
            return "CRITICAL"

        # Pillar 1: L2 Orderbook Microstructure (24%)
        p1_sc = ob_rep.avg_fidelity_score
        p1 = RealismPillarScore(
            pillar="L2_ORDERBOOK",
            label_cn="L2五档盘口深度/价差/OFI微结构",
            score=p1_sc,
            weight=0.24,
            status=_st(p1_sc),  # type: ignore[arg-type]
            key_metrics={
                "live_compared": ob_rep.live_compared_count,
                "avg_ofi_return_corr": ob_rep.avg_ofi_return_corr,
                "avg_otr": ob_rep.avg_order_to_trade_ratio,
                "zero_empty_books_pct": ob_rep.zero_empty_books_pct,
            },
            diagnosis=ob_rep.summary,
        )

        # Pillar 2: 1m Return Stylized Facts & Power-Law Volume Bursts (22%)
        # Guard cold-boot insufficient sample sizes (< 15 intraday sim minutes), matching Pillars 4 & 5:
        # until >= 15 simulated minutes accumulate, compute_facts_from_returns returns 0.0 for moments/kurtosis,
        # which would falsely flag a freshly started calibrated engine as CRITICAL (15/100).
        sim_mins_list = [int(x.sim.n_minutes) for x in sf_rep.items]
        avg_sim_mins = (sum(sim_mins_list) / len(sim_mins_list)) if sim_mins_list else 0.0
        calibrated_cnt = sum(1 for s in syms if s in self.sim_engines and bool(self.sim_engines[s]._live_facts))
        if avg_sim_mins < 15.0:
            warm_ratio = max(0.0, min(1.0, avg_sim_mins / 15.0))
            base_warm = 80.0 if calibrated_cnt > 0 else 75.0
            raw_sf = sf_rep.avg_fidelity_score if sf_rep.avg_fidelity_score > 0 else base_warm
            p2_sc = base_warm * (1.0 - warm_ratio) + raw_sf * warm_ratio
            p2_diag = (
                f"冷启动暖机中（平均已累积 {avg_sim_mins:.1f}/15 分钟，已加载实盘标定 {calibrated_cnt}/{len(syms)} 只）；"
                f"{sf_rep.summary or '待分钟样本充足后自动切换实测严苛评分'}"
            )
        else:
            p2_sc = sf_rep.avg_fidelity_score if sf_rep.avg_fidelity_score > 0 else 70.0
            p2_diag = sf_rep.summary or "1分钟波动率、厚尾峰度、量能脉冲与成交方向持续性追踪中"
        p2 = RealismPillarScore(
            pillar="STYLIZED_FACTS",
            label_cn="1分钟收益率典型事实与量能脉冲",
            score=round(p2_sc, 1),
            weight=0.22,
            status=_st(p2_sc),  # type: ignore[arg-type]
            key_metrics={
                "symbols_count": sf_rep.symbols_count,
                "avg_sim_minutes": round(avg_sim_mins, 1),
                "calibrated_symbols": calibrated_cnt,
                "raw_score": sf_rep.avg_fidelity_score,
            },
            diagnosis=p2_diag,
        )

        # Pillar 3: Sub-Second Tape & Tick-Print Microstructure (14%)
        p_tape_sc = tape_rep.avg_tape_fidelity_score if tape_rep.avg_tape_fidelity_score > 0 else 72.0
        p_tape = RealismPillarScore(
            pillar="TAPE_MICROSTRUCTURE",
            label_cn="逐笔成交手数/内外盘/大单与连击微结构",
            score=round(p_tape_sc, 1),
            weight=0.14,
            status=_st(p_tape_sc),  # type: ignore[arg-type]
            key_metrics={
                "symbols_count": tape_rep.symbols_count,
                "avg_tape_score": tape_rep.avg_tape_fidelity_score,
            },
            diagnosis=tape_rep.summary,
        )

        # Pillar 4: Cross-Stock PCA Multi-Factor Correlation (16%)
        p3_sc = (
            corr_rep.fidelity_score
            if (corr_rep.fidelity_score > 0 and corr_rep.aligned_sim_minutes >= 8)
            else 75.0
        )
        p3 = RealismPillarScore(
            pillar="CROSS_STOCK_CORR",
            label_cn="跨股多因子PCA联动与红利-科技跷跷板",
            score=round(p3_sc, 1),
            weight=0.16,
            status=_st(p3_sc),  # type: ignore[arg-type]
            key_metrics={
                "factor_source": corr_rep.factor_source,
                "aligned_sim_minutes": corr_rep.aligned_sim_minutes,
                "matrix_mae": corr_rep.matrix_mae,
                "same_sector_corr": corr_rep.sim_avg_same_sector_corr,
            },
            diagnosis=corr_rep.summary or "跨股多因子联动载荷已就绪",
        )

        # Pillar 5: Intraday 6-Bucket U-Curve & Lunch Repricing Gap (14%)
        sim_reg_bars = sum(b.sim_bars for b in reg_rep.buckets)
        p4_sc = reg_rep.regime_fidelity_score if (reg_rep.regime_fidelity_score > 0 and sim_reg_bars >= 60) else 75.0
        p4 = RealismPillarScore(
            pillar="INTRADAY_REGIME",
            label_cn="全天6时段量-波解耦U型曲线与午休跳空",
            score=round(p4_sc, 1),
            weight=0.14,
            status=_st(p4_sc),  # type: ignore[arg-type]
            key_metrics={
                "current_regime": reg_rep.current_sim_regime,
                "vol_curve_mae": reg_rep.volume_curve_mae,
                "sigma_curve_mae": reg_rep.volatility_curve_mae,
                "lunch_gap_live_bp": reg_rep.live_mean_lunch_gap_bps,
                "lunch_gap_sim_bp": reg_rep.sim_mean_lunch_gap_bps,
            },
            diagnosis=reg_rep.summary,
        )

        # Pillar 6: Exchange Rules & Integrity (10%)
        surv_on = 1.0 if self.surveillance.enabled else 0.0
        t1_on = 1.0 if self.account.t_plus_1_enabled else 0.5
        cage_on = 1.0 if self.price_cage_enabled else 0.5
        book_ok_frac = ob_rep.zero_empty_books_pct / 100.0
        p5_sc = round((0.45 * book_ok_frac + 0.25 * surv_on + 0.15 * t1_on + 0.15 * cage_on) * 100.0, 1)
        p5 = RealismPillarScore(
            pillar="EXCHANGE_INTEGRITY",
            label_cn="沪深交易所制度完备度(T+1/笼子/监管/零空盘)",
            score=p5_sc,
            weight=0.10,
            status=_st(p5_sc),  # type: ignore[arg-type]
            key_metrics={
                "surveillance_enabled": self.surveillance.enabled,
                "t_plus_1_enabled": self.account.t_plus_1_enabled,
                "price_cage_enabled": self.price_cage_enabled,
                "zero_empty_books_pct": ob_rep.zero_empty_books_pct,
            },
            diagnosis=f"T+1={'开' if self.account.t_plus_1_enabled else '关'}，2%笼子={'开' if self.price_cage_enabled else '关'}，交易所监管={'开' if self.surveillance.enabled else '关'}，零空盘率 {ob_rep.zero_empty_books_pct:.0f}%",
        )

        pillars = [p1, p2, p_tape, p3, p4, p5]
        overall = round(sum(p.score * p.weight for p in pillars), 1)
        grade = "S" if overall >= 88.0 else ("A" if overall >= 80.0 else ("B" if overall >= 70.0 else ("C" if overall >= 58.0 else "D")))
        gaps = [f"{p.label_cn}({p.score:.1f}分)" for p in sorted(pillars, key=lambda x: x.score) if p.score < 72.0]
        summary = (
            f"{now_cn_str()} 全维度 A 股实盘拟真度总评：{overall:.1f}/100 ({grade}级) — "
            + " | ".join(f"{p.pillar}:{p.score:.0f}" for p in pillars)
        )
        scorecard = RealismScorecardResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_session=get_cn_market_status(),
            symbols_evaluated=len(syms),
            overall_score=overall,
            grade=grade,  # type: ignore[arg-type]
            pillars=pillars,
            worst_gaps=gaps,
            auto_heal_recommended=bool(gaps or overall < 75.0),
            summary=summary,
        )
        drifted_syms = [
            x.symbol for x in ob_rep.items
            if x.live_top5_rmb > 0 and (x.depth_ratio < 0.62 or x.depth_ratio > 1.60)
        ]
        self._record_realism_point(scorecard, drifted_depth_symbols=drifted_syms, auto_healed=False, trigger_reason="SCORECARD_EVAL")
        return scorecard

    def _record_realism_point(
        self,
        sc: RealismScorecardResponse,
        drifted_depth_symbols: Optional[list[str]] = None,
        auto_healed: bool = False,
        trigger_reason: str = "",
    ) -> None:
        self._realism_history.append(
            RealismHistoryPoint(
                timestamp=sc.timestamp,
                cst_time=sc.cst_time,
                market_session=sc.market_session,
                overall_score=sc.overall_score,
                grade=sc.grade,
                pillar_scores={p.pillar: round(float(p.score), 1) for p in sc.pillars},
                drifted_depth_symbols=list(drifted_depth_symbols or []),
                auto_healed=auto_healed,
                trigger_reason=trigger_reason,
            )
        )

    async def run_realism_watchdog_once_async(
        self,
        symbols: Optional[list[str]] = None,
        force_heal: bool = False,
    ) -> RealismHistoryPoint:
        """
        Closed-Loop 6-Pillar Realism Drift Watchdog & Auto-Healer:
        Evaluates all 6 realism pillars and per-symbol SIM-vs-LIVE L5 depth ratios.
        When drift exceeds tolerance (overall < threshold, any pillar < 68, or L5 depth ratio outside [0.62, 1.60]),
        executes lightweight non-destructive re-anchoring (never alters prices or user orders) and records telemetry.
        """
        self._last_realism_check_ts = time.time()
        syms = [normalize_symbol(s) for s in (symbols or self.watchlist[:12])]
        before = await self.get_realism_scorecard_async(symbols=syms, refresh_live=False)
        drifted_syms: list[str] = []
        for s in syms:
            sim = self.sim_engines.get(s)
            live = self.live_engines.get(s)
            if sim is None or live is None or live.last_quote is None:
                continue
            lq = live.last_quote
            live_l5 = sum(p * v for p, v in lq.bids[:5]) + sum(p * v for p, v in lq.asks[:5])
            if live_l5 <= 0:
                continue
            snap = sim.snapshot()
            sim_l5 = sum(lv.price * lv.volume for lv in snap.bids[:5]) + sum(lv.price * lv.volume for lv in snap.asks[:5])
            ratio = sim_l5 / live_l5 if live_l5 > 0 else 1.0
            if ratio < 0.62 or ratio > 1.60:
                drifted_syms.append(s)

        low_pillars = [p.pillar for p in before.pillars if p.score < 68.0]
        needs_heal = force_heal or (
            self._realism_auto_heal_enabled
            and (before.overall_score < self._realism_drift_threshold or bool(low_pillars) or bool(drifted_syms))
        )
        if not needs_heal:
            return self._realism_history[-1]

        healed_actions: list[str] = []
        # 1. Re-anchor drifted L5 orderbooks directly from cached live quotes (zero price jump, zero user disruption)
        reanchored = 0
        for s in (drifted_syms or syms):
            sim = self.sim_engines.get(s)
            live = self.live_engines.get(s)
            if sim and live and live.last_quote is not None:
                res_c = sim.sync_live_microstructure(
                    live_quote=live.last_quote,
                    sync_price=False,
                    has_user_activity=self._symbol_has_user_activity(s),
                )
                if res_c.get("book_valid_continuous"):
                    reanchored += 1
        if reanchored > 0:
            healed_actions.append(f"L5深度纠偏{reanchored}只")

        # 2. Refresh 1m stylized facts on any symbol still on PRIOR (no live facts yet) when live intraday is already available
        sf_refit = 0
        for s in syms:
            sim = self.sim_engines.get(s)
            live = self.live_engines.get(s)
            if sim and live and len(live.intraday) >= 20 and not sim._live_facts:
                sim.apply_live_stylized_facts(live.intraday)
                sf_refit += 1
        if sf_refit > 0:
            healed_actions.append(f"1m典型事实重拟合{sf_refit}只")

        # 3. Re-fit PCA factor model if still on PRIOR and >=4 symbols have live intraday
        if self._factor_source not in ("LIVE", "LIVE_PCA"):
            live_ready = [s for s in self.watchlist if s in self.live_engines and len(self.live_engines[s].intraday) >= 25]
            if len(live_ready) >= 4:
                self.fit_factor_model_from_live_intraday(live_ready[:24])
                healed_actions.append("跨股PCA多因子重拟合")

        # 4. Phase-lock any drifted watchlist SIM clocks back to active_symbol so cross-stock correlation stays aligned
        anchor_e = self.sim_engines.get(self.active_symbol)
        if anchor_e is not None:
            synced_clks = 0
            for s, se in self.sim_engines.items():
                if s == self.active_symbol:
                    continue
                if (
                    se.sim_clock.date() == anchor_e.sim_clock.date()
                    and abs((se.sim_clock - anchor_e.sim_clock).total_seconds()) > 60.0
                ):
                    se.sim_clock = anchor_e.sim_clock
                    se._last_bar_minute = anchor_e.sim_clock.minute
                    synced_clks += 1
            if synced_clks > 0:
                healed_actions.append(f"跨股时钟锁相{synced_clks}只")

        after = await self.get_realism_scorecard_async(symbols=syms, refresh_live=False)
        self._realism_auto_heal_count += 1
        self._last_realism_heal_ts = time.time()
        reason_parts: list[str] = []
        if before.overall_score < self._realism_drift_threshold:
            reason_parts.append(f"总分{before.overall_score:.1f}<{self._realism_drift_threshold:.0f}")
        if low_pillars:
            reason_parts.append(f"低分支柱:{','.join(low_pillars)}")
        if drifted_syms:
            reason_parts.append(f"深度偏离:{len(drifted_syms)}只")
        if force_heal and not reason_parts:
            reason_parts.append("手动触发巡检自愈")
        reason_str = "；".join(reason_parts) or "定期巡检自愈"
        delta = round(after.overall_score - before.overall_score, 1)
        self._last_auto_heal_summary = (
            f"{now_cn_str()} 后台自愈({reason_str})：{before.overall_score:.1f} → {after.overall_score:.1f} ({delta:+.1f}分) — "
            + (" / ".join(healed_actions) if healed_actions else "已确认全支柱在阈值内")
        )
        # Upgrade latest recorded history point to mark auto_healed=True
        if self._realism_history:
            self._realism_history.pop()
        self._record_realism_point(after, drifted_depth_symbols=drifted_syms, auto_healed=True, trigger_reason=reason_str)
        return self._realism_history[-1]

    def configure_realism_auto_heal(self, req: RealismAutoHealConfigRequest) -> RealismHistoryResponse:
        if req.enabled is not None:
            self._realism_auto_heal_enabled = bool(req.enabled)
        if req.drift_threshold_score is not None:
            self._realism_drift_threshold = float(req.drift_threshold_score)
        if req.interval_sec is not None:
            self._realism_watchdog_interval_sec = float(req.interval_sec)
        return self.get_realism_history()

    def get_realism_history(self) -> RealismHistoryResponse:
        pts = list(self._realism_history)
        latest_sc = pts[-1].overall_score if pts else 0.0
        avg_sc = round(sum(p.overall_score for p in pts) / len(pts), 1) if pts else 0.0
        summary = (
            f"6支柱拟真度闭环监控（样本 {len(pts)} 次，后台自愈 {'开启' if self._realism_auto_heal_enabled else '关闭'}，"
            f"阈值 {self._realism_drift_threshold:.0f}分，累计自愈 {self._realism_auto_heal_count} 次）："
            f"最新总分 {latest_sc:.1f}，会话均分 {avg_sc:.1f}。"
        )
        return RealismHistoryResponse(
            timestamp=time.time(),
            auto_heal_enabled=self._realism_auto_heal_enabled,
            drift_threshold_score=self._realism_drift_threshold,
            interval_sec=self._realism_watchdog_interval_sec,
            total_auto_heals=self._realism_auto_heal_count,
            last_check_ts=self._last_realism_check_ts,
            last_heal_ts=self._last_realism_heal_ts,
            last_auto_heal_summary=self._last_auto_heal_summary,
            samples_count=len(pts),
            latest_overall_score=latest_sc,
            avg_session_score=avg_sc,
            points=pts,
            summary=summary,
        )

    async def heal_sim_realism_async(
        self,
        symbols: Optional[list[str]] = None,
    ) -> RealismHealResponse:
        """One-click self-healing calibration across all live-anchored realism pillars (L5 book + 1m facts + PCA corr + intraday U-curves)."""
        syms = [normalize_symbol(s) for s in (symbols or self.watchlist[:12])]
        before = await self.get_realism_scorecard_async(symbols=syms, refresh_live=False)
        actions: list[str] = []

        # 1. Calibrate L5 orderbook depth & shape from fresh Tencent live quotes
        try:
            cal = await self.calibrate_sim_from_live_async(
                LiveCalibrationRequest(symbols=syms, sync_prices=False, refresh_profiles=False)
            )
            actions.append(f"L2五档实盘深度对齐：同步 {cal.calibrated_count} 只标的（连续有效五档 {cal.continuous_book_samples} 只）")
        except Exception as e:
            actions.append(f"L2五档对齐跳过({type(e).__name__})")

        # 2. Recalibrate 1m stylized facts & stochastic volatility targets
        try:
            sf = await self.get_stylized_facts_async(symbols=syms, refresh_live=True)
            actions.append(f"1分钟典型事实重标定：覆盖 {sf.symbols_count} 只标的")
        except Exception as e:
            actions.append(f"典型事实重标定跳过({type(e).__name__})")

        # 3. Recalibrate multi-factor PCA cross-stock correlation loadings
        try:
            cf = await self.get_correlation_fidelity_async(symbols=syms, refresh_live=True)
            actions.append(f"跨股多因子PCA联动重拟合：来源={cf.factor_source}，对齐 {cf.aligned_live_minutes} 分钟")
        except Exception as e:
            actions.append(f"跨股联动重拟合跳过({type(e).__name__})")

        # 4. Phase-lock watchlist SIM clocks & hydrate missing real EastMoney margin-financing crowding
        anchor_e = self.sim_engines.get(self.active_symbol)
        if anchor_e is not None:
            synced_clks = 0
            for s, se in self.sim_engines.items():
                if s == self.active_symbol:
                    continue
                if (
                    se.sim_clock.date() == anchor_e.sim_clock.date()
                    and abs((se.sim_clock - anchor_e.sim_clock).total_seconds()) > 60.0
                ):
                    se.sim_clock = anchor_e.sim_clock
                    se._last_bar_minute = anchor_e.sim_clock.minute
                    synced_clks += 1
            if synced_clks > 0:
                actions.append(f"跨股时钟锁相：同步 {synced_clks} 只标的至 {anchor_e.sim_clock.strftime('%H:%M:%S')}")

        unhydrated = [
            s for s in syms
            if s in self.sim_engines and self.sim_engines[s].margin_crowding_score <= 0.0
        ][:6]
        if unhydrated:
            try:
                res_m = await asyncio.gather(
                    *(self.get_lhb_margin_async(s) for s in unhydrated),
                    return_exceptions=True,
                )
                hydrated_n = sum(
                    1 for s in unhydrated
                    if s in self.sim_engines and self.sim_engines[s].margin_crowding_score > 0.0
                )
                if hydrated_n > 0:
                    actions.append(f"两融杠杆拥挤度标定：补全 {hydrated_n}/{len(unhydrated)} 只实盘融资余额")
            except Exception:
                pass

        after = await self.get_realism_scorecard_async(symbols=syms, refresh_live=False)
        delta = round(after.overall_score - before.overall_score, 1)
        summary = (
            f"{now_cn_str()} 拟真度一键自愈完成：总分 {before.overall_score:.1f} → {after.overall_score:.1f} ({delta:+.1f}分，{after.grade}级)，"
            f"执行 {len(actions)} 项实盘闭环标定。"
        )
        return RealismHealResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            score_before=before.overall_score,
            score_after=after.overall_score,
            actions_taken=actions,
            scorecard_after=after,
            summary=summary,
        )

    async def get_tape_fidelity_async(
        self,
        symbols: Optional[list[str]] = None,
        refresh_live: bool = False,
    ) -> TapeFidelityResponse:
        """
        Real-Time Sub-Second Tick-Tape Microstructure Fidelity Monitor (实盘 vs 拟真逐笔成交手数/内外盘/大单占比/连击持续性对照):
        Compares SIM realized tick tape against live Tencent tick distribution & exchange outer/inner volumes.
        """
        from backend.engine.orderbook_fidelity import evaluate_tape_fidelity

        syms: list[str] = []
        for raw in (symbols or self.watchlist)[:15]:
            try:
                m = await self.ensure_symbol(raw)
                if m.symbol not in syms:
                    syms.append(m.symbol)
            except Exception:
                continue

        if refresh_live and syms:
            try:
                qmap = await self.feed.fetch_quotes_batch(syms)
                for s, q in qmap.items():
                    if s in self.live_engines:
                        self.live_engines[s].on_quote(q)
            except Exception:
                pass

        items: list[TapeFidelityItem] = []
        for s in syms:
            sim = self.sim_engines.get(s)
            if sim is None:
                continue
            live = self.live_engines.get(s)
            lq = live.last_quote if live else None
            vp = sim.volume_profile
            if vp is not None and vp.real_daily_prints >= 20 and 0.0 < vp.empirical_buy_aggressor_pct < 100.0:
                live_outer_pct = vp.empirical_buy_aggressor_pct
            elif lq is not None and (lq.outer_lots + lq.inner_lots) > 0:
                live_outer_pct = (lq.outer_lots / (lq.outer_lots + lq.inner_lots)) * 100.0
            else:
                live_outer_pct = 50.0

            live_med = vp.tick_lots_median if vp else sim._tick_lots_median
            live_p90 = vp.tick_lots_p90 if vp else sim._tick_lots_p90
            live_big = vp.big_trade_share_pct if vp else 22.0
            live_acf = vp.empirical_sign_acf1 if vp else sim._live_sign_acf1

            items.append(
                evaluate_tape_fidelity(
                    symbol=s,
                    name=self.metas[s].name,
                    cap_tier=sim._cap_tier(),
                    sim_tape=sim.get_tape_microstructure_stats(),
                    live_outer_buy_pct=live_outer_pct,
                    live_median_lots=live_med,
                    live_p90_lots=live_p90,
                    live_big_order_share_pct=live_big,
                    live_sign_acf1=live_acf,
                )
            )

        n = len(items)
        avg_sc = round(sum(x.tape_fidelity_score for x in items) / n, 1) if n else 0.0
        summary = f"{now_cn_str()} 逐笔微结构（手数分位/内外盘/大单占比/连击持续性）实盘对照：{n}只标的，平均拟真度 {avg_sc:.1f}/100。"
        return TapeFidelityResponse(
            timestamp=time.time(),
            cst_time=now_cn_str(),
            market_session=get_cn_market_status(),
            symbols_count=n,
            avg_tape_fidelity_score=avg_sc,
            items=items,
            summary=summary,
        )

    async def compute_impact_matrix_async(self, req: ImpactMatrixRequest) -> ImpactMatrixResponse:
        """
        Cross-Stock Real-Volume & Orderbook Sweep Impact Comparison Lab (跨盘股真实量能冲击对比实验室):
        Compares real per-stock trading volume DNA (ADV20, trades/min, median lots, retail share) AND exact
        non-destructive L2 sweep fill % / slippage bps / book-exhaustion for a uniform RMB order across stocks!
        """
        syms: list[str] = []
        if req.symbols:
            raw_list = list(req.symbols)[:20]
        else:
            # Stratified cross-tier sampling across tradable watchlist (MICRO / SMALL / MID / MEGA)
            # so micro-cap thin books (e.g. ST华谊/朝阳科技) and mega-cap deep books (茅台/宁德/中芯)
            # are ALWAYS compared side-by-side instead of slicing only the top 8 large-caps!
            index_codes = {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
            buckets: dict[str, list[tuple[float, str]]] = {"MICRO": [], "SMALL": [], "MID": [], "MEGA": []}
            for cand in self.watchlist:
                if cand in index_codes:
                    continue
                m_c = self.metas.get(cand)
                s_c = self.sim_engines.get(cand)
                if m_c is None or s_c is None:
                    continue
                if "指数" in m_c.name:
                    continue
                t_key = s_c._cap_tier()
                buckets.setdefault(t_key, []).append((s_c._band_1pct_rmb(), cand))
            raw_list = []
            for t_key in ("MICRO", "SMALL", "MID", "MEGA"):
                items_t = sorted(buckets.get(t_key, []), key=lambda x: x[0])
                if len(items_t) <= 4:
                    raw_list.extend(sym for _, sym in items_t)
                else:
                    # Spread picks evenly across the tier's liquidity quantiles (thinnest -> deepest)
                    idxs = sorted({0, len(items_t) // 3, (2 * len(items_t)) // 3, len(items_t) - 1})
                    raw_list.extend(items_t[i][1] for i in idxs)
            if not raw_list:
                raw_list = list(self.watchlist[:8])

        for raw in raw_list[:20]:
            try:
                meta = await self.ensure_symbol(raw)
                if meta.symbol not in syms:
                    syms.append(meta.symbol)
            except Exception:
                continue

        if req.hydrate_real_volume and syms:
            await asyncio.gather(*(self.get_stock_volume_profile_async(s) for s in syms), return_exceptions=True)

        rows: list[ImpactMatrixRow] = []
        for s in syms:
            meta = self.metas[s]
            sim = self.sim_engines[s]
            snap = self.get_orderbook(s)
            lp = max(0.01, snap.last_price)
            qty = max(100, int(req.order_rmb // (lp * 100.0)) * 100)
            book = sim.book if self.mode == MarketMode.SIM else self.live_engines[s].book

            pv_b = book.preview_match(Side.BUY, OrderType.MARKET_IOC, None, qty)
            pv_s = book.preview_match(Side.SELL, OrderType.MARKET_IOC, None, qty)

            b_fill_pct = round((pv_b["immediate_fill_qty"] / qty) * 100.0, 1)
            s_fill_pct = round((pv_s["immediate_fill_qty"] / qty) * 100.0, 1)
            b_bench = pv_b["benchmark_price"] or lp
            s_bench = pv_s["benchmark_price"] or lp
            b_slip = round(((pv_b["est_avg_price"] - b_bench) / b_bench) * 10_000.0, 2) if (pv_b["immediate_fill_qty"] > 0 and b_bench > 0) else 0.0
            s_slip = round(((s_bench - pv_s["est_avg_price"]) / s_bench) * 10_000.0, 2) if (pv_s["immediate_fill_qty"] > 0 and s_bench > 0) else 0.0
            b_exh = pv_b["immediate_fill_qty"] < qty or pv_b["available_opposing_qty"] <= qty
            s_exh = pv_s["immediate_fill_qty"] < qty or pv_s["available_opposing_qty"] <= qty

            ask5_rmb = round(sum(l.price * l.volume for l in snap.asks[:5]), 2)
            bid5_rmb = round(sum(l.price * l.volume for l in snap.bids[:5]), 2)
            adv20 = round(sim._adv_20d_rmb if sim._adv_20d_rmb > 0 else sim._effective_daily_turnover_rmb(), 2)
            vp = sim.volume_profile
            med_lots = int(vp.tick_lots_median if vp else max(1, sim._tick_lots_median or sim._base_level_lots() // 5))
            ret_pct = float(vp.retail_trade_share_pct if vp else round(sim._base_retail_share * 100.0, 1))

            rows.append(
                ImpactMatrixRow(
                    symbol=s,
                    name=meta.name,
                    cap_tier=sim._cap_tier(),
                    float_cap_yi=round(sim._base_fcap_yi or meta.float_cap_yi, 2),
                    adv_20d_rmb=adv20,
                    real_trades_per_min=sim._calibrated_trades_per_min,
                    tick_lots_median=med_lots,
                    retail_trade_share_pct=ret_pct,
                    last_price=lp,
                    band_1pct_rmb=round(sim._band_1pct_rmb(), 2),
                    ask5_rmb=ask5_rmb,
                    bid5_rmb=bid5_rmb,
                    test_quantity=qty,
                    buy_fill_pct=b_fill_pct,
                    buy_slippage_bps=max(0.0, b_slip),
                    buy_exhausts_book=b_exh,
                    sell_fill_pct=s_fill_pct,
                    sell_slippage_bps=max(0.0, s_slip),
                    sell_exhausts_book=s_exh,
                    attention_score=sim.attention_score,
                    retail_entry_rate_mult=sim.retail_entry_rate_mult,
                )
            )

        rows.sort(key=lambda r: r.band_1pct_rmb)

        tier_labels = {
            "MICRO": "微盘/ST",
            "SMALL": "小盘股",
            "MID": "中盘股",
            "MEGA": "大盘/权重",
        }
        tier_summary: list[ImpactTierSummary] = []
        for tk in ("MICRO", "SMALL", "MID", "MEGA"):
            grp = [r for r in rows if r.cap_tier == tk]
            if not grp:
                continue
            n_g = len(grp)
            tier_summary.append(
                ImpactTierSummary(
                    cap_tier=tk,
                    tier_label_cn=tier_labels[tk],
                    stock_count=n_g,
                    avg_band_1pct_rmb=round(sum(r.band_1pct_rmb for r in grp) / n_g, 2),
                    avg_bid5_rmb=round(sum(r.bid5_rmb for r in grp) / n_g, 2),
                    avg_ask5_rmb=round(sum(r.ask5_rmb for r in grp) / n_g, 2),
                    avg_buy_slippage_bps=round(sum(r.buy_slippage_bps for r in grp) / n_g, 2),
                    avg_sell_slippage_bps=round(sum(r.sell_slippage_bps for r in grp) / n_g, 2),
                    avg_buy_fill_pct=round(sum(r.buy_fill_pct for r in grp) / n_g, 1),
                    avg_sell_fill_pct=round(sum(r.sell_fill_pct for r in grp) / n_g, 1),
                    exhaustion_count=sum(1 for r in grp if r.buy_exhausts_book or r.sell_exhausts_book),
                )
            )

        if rows:
            thin, deep = rows[0], rows[-1]
            _tier_cn = {"MEGA": "大盘", "MID": "中盘", "SMALL": "小盘", "MICRO": "微盘"}
            thin_tier_cn = _tier_cn.get(thin.cap_tier, thin.cap_tier)
            deep_tier_cn = _tier_cn.get(deep.cap_tier, deep.cap_tier)
            summary = (
                f"统一模拟 ¥{req.order_rmb / 1e4:.0f}万 市价扫盘对比（横跨 {len(tier_summary)} 档分层 · 共 {len(rows)} 只）："
                f"最轻盘【{thin.name}({thin_tier_cn})】1%冲击容量仅 ¥{thin.band_1pct_rmb / 1e4:.1f}万（砸盘滑点 {thin.sell_slippage_bps:.1f}bp / {'击穿买盘' if thin.sell_exhausts_book else '未击穿'}）；"
                f"最深盘【{deep.name}({deep_tier_cn})】1%冲击容量达 ¥{deep.band_1pct_rmb / 1e4:.1f}万（砸盘滑点 {deep.sell_slippage_bps:.1f}bp）。"
            )
        else:
            summary = "无可用标的参与流动性冲击对比。"
        return ImpactMatrixResponse(
            timestamp=time.time(),
            order_rmb=req.order_rmb,
            rows=rows,
            tier_summary=tier_summary,
            summary=summary,
        )

    def _prune_order_rate_window(self) -> int:
        cutoff = time.time() - 60.0
        while self._order_timestamps_60s and self._order_timestamps_60s[0] < cutoff:
            self._order_timestamps_60s.popleft()
        return len(self._order_timestamps_60s)

    def get_circuit_breaker_status(self) -> CircuitBreakerStatusResponse:
        acct = self.get_account_snapshot()
        cnt60 = self._prune_order_rate_window()
        if self.cb_kill_switch_active:
            summ = "🚨 Kill-Switch 全局紧急停止已激活！所有新委托已被硬阻断。"
        elif self.cb_tripped:
            summ = f"⛔ 熔断器已触发（{self.cb_trip_reason}）：禁止新开多仓，仅放行减仓卖出。"
        elif self.cb_enabled:
            summ = f"🟢 熔断护栏运行中（回撤上限 {self.cb_max_drawdown_pct:.1f}% / 日亏上限 {self.cb_max_daily_loss_pct:.1f}% / 限流 {self.cb_max_orders_per_minute}单/分，近60秒 {cnt60} 单）。"
        else:
            summ = "⚪ 账户熔断护栏未开启（可按需启用最大回撤/日亏/防程序化死循环频控）。"
        return CircuitBreakerStatusResponse(
            enabled=self.cb_enabled,
            tripped=self.cb_tripped,
            kill_switch_active=self.cb_kill_switch_active,
            trip_reason=self.cb_trip_reason,
            tripped_at=self.cb_tripped_at,
            max_drawdown_pct=self.cb_max_drawdown_pct,
            max_daily_loss_pct=self.cb_max_daily_loss_pct,
            max_orders_per_minute=self.cb_max_orders_per_minute,
            auto_cancel_open_on_trip=self.cb_auto_cancel_open_on_trip,
            auto_pause_algos_on_trip=self.cb_auto_pause_algos_on_trip,
            current_drawdown_pct=acct.max_drawdown_pct,
            current_day_pnl_pct=acct.day_pnl_pct,
            orders_last_60s=cnt60,
            summary=summ,
        )

    async def configure_circuit_breaker_async(self, req: CircuitBreakerConfigRequest) -> CircuitBreakerStatusResponse:
        if req.enabled is not None:
            self.cb_enabled = req.enabled
        if req.max_drawdown_pct is not None:
            self.cb_max_drawdown_pct = float(req.max_drawdown_pct)
        if req.max_daily_loss_pct is not None:
            self.cb_max_daily_loss_pct = float(req.max_daily_loss_pct)
        if req.max_orders_per_minute is not None:
            self.cb_max_orders_per_minute = int(req.max_orders_per_minute)
        if req.auto_cancel_open_on_trip is not None:
            self.cb_auto_cancel_open_on_trip = req.auto_cancel_open_on_trip
        if req.auto_pause_algos_on_trip is not None:
            self.cb_auto_pause_algos_on_trip = req.auto_pause_algos_on_trip
        if req.reset_trip:
            self.cb_tripped = False
            self.cb_trip_reason = ""
            self.cb_tripped_at = None
            self._order_timestamps_60s.clear()
        if req.kill_switch_active is not None:
            was_ks = self.cb_kill_switch_active
            self.cb_kill_switch_active = req.kill_switch_active
            if req.kill_switch_active and not was_ks:
                await self._execute_trip_actions("手动激活全局紧急停止 Kill-Switch")
        self.hub.emit(
            "CIRCUIT_BREAKER_UPDATED",
            f"硬熔断风控护栏已更新：启用={self.cb_enabled}，最大回撤≤{self.cb_max_drawdown_pct:.1f}%，日亏≤{self.cb_max_daily_loss_pct:.1f}%，限频≤{self.cb_max_orders_per_minute}笔/分，Kill-Switch={self.cb_kill_switch_active}",
            source="RISK",
            severity="WARN" if (self.cb_kill_switch_active or self.cb_tripped) else "INFO",
            payload={
                "enabled": self.cb_enabled,
                "max_drawdown_pct": self.cb_max_drawdown_pct,
                "max_daily_loss_pct": self.cb_max_daily_loss_pct,
                "max_orders_per_minute": self.cb_max_orders_per_minute,
                "kill_switch_active": self.cb_kill_switch_active,
            },
        )
        return self.get_circuit_breaker_status()

    async def _execute_trip_actions(self, reason: str) -> None:
        self.cb_tripped = True
        self.cb_trip_reason = reason
        self.cb_tripped_at = time.time()
        cancelled_n = 0
        paused_algos = 0
        if self.cb_auto_cancel_open_on_trip:
            cancelled = await self.cancel_all_open_orders(force=False)
            cancelled_n = len(cancelled)
        if self.cb_auto_pause_algos_on_trip:
            for t in self.algo_tasks.values():
                if t.status == "ACTIVE":
                    t.status = "CANCELLED"
                    t.last_message = f"熔断器自动中止：{reason}"
                    paused_algos += 1
            if paused_algos > 0:
                self._save_algo_tasks()
        self.hub.emit(
            "CIRCUIT_BREAKER_TRIPPED",
            f"🚨 账户风控熔断触发：{reason}（自动撤单 {cancelled_n} 笔，中止算法 {paused_algos} 个）",
            source="SYSTEM:CIRCUIT_BREAKER",
            severity="CRITICAL",
            payload={"reason": reason, "cancelled_orders": cancelled_n, "paused_algos": paused_algos},
        )

    async def _check_circuit_breaker(self, side: Side) -> Optional[str]:
        if self.cb_kill_switch_active:
            return "熔断拦截：全局紧急停止 Kill-Switch 已激活，禁止一切委托提交"
        if not self.cb_enabled:
            return None

        cnt60 = self._prune_order_rate_window()
        acct = self.get_account_snapshot()
        trip_why = ""
        if cnt60 >= self.cb_max_orders_per_minute:
            trip_why = f"程序化防失控频控触发（60秒内委托达 {cnt60} 笔 ≥ 上限 {self.cb_max_orders_per_minute} 笔）"
        elif acct.max_drawdown_pct >= self.cb_max_drawdown_pct:
            trip_why = f"账户最大回撤 {acct.max_drawdown_pct:.2f}% 触及熔断红线 {self.cb_max_drawdown_pct:.1f}%"
        elif acct.day_pnl_pct <= -self.cb_max_daily_loss_pct:
            trip_why = f"账户当日亏损 {acct.day_pnl_pct:.2f}% 触及日亏熔断线 -{self.cb_max_daily_loss_pct:.1f}%"

        if trip_why and not self.cb_tripped:
            await self._execute_trip_actions(trip_why)

        if self.cb_tripped and side == Side.BUY:
            return f"熔断拦截（禁止新开仓）：{self.cb_trip_reason}"
        return None

    async def get_stock_volume_profile_async(
        self,
        symbol: str,
        refresh: bool = False,
        klines_override: Optional[list[KlineBar]] = None,
    ):
        """
        Fetch dedicated real per-stock trading volume DNA (Tencent tick cadence + midday lot distribution +
        20D/5D ADV & volatility + 同花顺人气榜 rank) and immediately calibrate SimStockEngine!
        """
        meta = await self.ensure_symbol(symbol)
        sym = meta.symbol
        now = time.time()
        cached = self._vol_profile_cache.get(sym)
        if not refresh and cached and (now - cached[0]) < 300.0:
            prof = cached[1]
            sim = self.sim_engines.get(sym)
            if sim and sim.volume_profile is None:
                sim.apply_volume_profile(prof)
            return prof

        hr = await self.get_ths_hot_rank_async(limit=100)
        hr_map = {item.symbol: item for item in hr.items}
        bars = klines_override if klines_override else (self.live_engines[sym].klines_1d or None)
        if not bars:
            bars = await self.get_klines_async(sym, period="1d")

        sim = self.sim_engines.get(sym)
        fcap = float((sim._base_fcap_yi if sim else 0.0) or meta.float_cap_yi or 0.0)
        live_q = self.live_engines[sym].last_quote if sym in self.live_engines else None
        prof = await self.feed.fetch_stock_volume_profile(
            sym,
            name=meta.name,
            klines_1d=bars,
            float_cap_yi=fcap,
            hot_rank_map=hr_map,
            live_quote=live_q,
        )
        self._vol_profile_cache[sym] = (now, prof)
        if sim is not None:
            sim.apply_volume_profile(prof)
        return prof

    async def get_market_attention_async(self, symbol: str):
        """Get live Small/Mid-Cap Visibility & Retail Discovery telemetry (热度/曝光阶段/散户入场率倍率/情绪)."""
        meta = await self.ensure_symbol(symbol)
        sim = self.sim_engines[meta.symbol]
        if sim.volume_profile is None:
            try:
                await self.get_stock_volume_profile_async(meta.symbol)
            except Exception:
                pass
        return sim.get_attention_snapshot()

    async def configure_margin(self, enabled: bool, max_leverage: float = 2.0, annual_rate_pct: float = 8.35):
        self.account.configure_margin(enabled=enabled, max_leverage=max_leverage, annual_rate_pct=annual_rate_pct)
        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)
        return self.get_margin_status()

    async def repay_margin_debt(self, amount: float):
        res = self.account.repay_margin_debt(amount, self._latest_price_map())
        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)
        return res

    def get_short_book(self) -> ShortBookResponse:
        return self.account.get_short_book(self._latest_price_map())

    async def short_sell_async(self, req: ShortSellRequest) -> ShortActionResponse:
        """
        Authentic Chinese A-Share Securities Lending Short Sell (融券卖出):
        - Requires margin_enabled=True and sufficient collateral buying power.
        - Enforces A-share Uptick Rule (提价规则: 报单价 >= 最新成交价) & forbids shorting into limit-down seal.
        - Matches against the real finite-liquidity L2 bid book and locks net proceeds into frozen_proceeds.
        """
        if not self.account.margin_enabled:
            raise ValueError("请先开启两融信用账户 (POST /api/v1/account/margin/config) 再执行融券卖出")
        meta = await self.ensure_symbol(req.symbol)
        sym = meta.symbol
        if meta.board == "ST" or "ST" in meta.name.upper():
            raise ValueError(f"{meta.name}({sym}) 为风险警示(ST/*ST)标的，依据交易所两融细则禁止融券卖出")
        ok_q, err_q = validate_buy_quantity(meta.board, req.quantity)
        if not ok_q:
            raise ValueError(f"融券卖出数量不符合板规：{err_q}")

        async with self._get_symbol_lock(sym):
            snap = self.get_orderbook(sym)
            if snap.is_limit_down or not snap.bids:
                raise ValueError(f"{meta.name}({sym}) 当前跌停封死或无买盘对手，禁止融券卖出")

            # Authentic A-Share Uptick Rule (沪深交易所融券卖出提价规则)
            if req.uptick_guard and req.price is not None and snap.last_price > 0:
                if req.price + 1e-6 < snap.last_price:
                    raise ValueError(
                        f"违反 A 股融券卖出提价规则：报单价 ¥{req.price:.2f} 低于最新成交价 ¥{snap.last_price:.2f}"
                    )

            ref_p = req.price if req.price is not None else snap.last_price
            est_notional = ref_p * req.quantity
            ms0 = self.get_margin_status()
            if est_notional > ms0.margin_buying_power + 1e-6:
                raise ValueError(
                    f"融券授信额度不足：本次融券需担保额度 ¥{est_notional:,.2f}，当前可用两融额度 ¥{ms0.margin_buying_power:,.2f}"
                )

            # Match against real finite-liquidity L2 orderbook (IOC so no unmanaged orphan rests on book)
            exec_otype = OrderType.LIMIT_IOC if req.price is not None else OrderType.BEST_5_IOC
            p_cents = to_cents(req.price if req.price is not None else snap.limit_down)
            if self.mode == MarketMode.SIM:
                sim = self.sim_engines[sym]
                mres = sim.book.match_order(
                    Side.SELL, exec_otype, p_cents, req.quantity,
                    owner="USER", user_order_id=f"SH_{uuid.uuid4().hex[:8]}",
                )
                if mres.filled_qty > 0:
                    sim.record_user_trade_impact(Side.SELL, mres)
                t_str = sim.sim_time_str
            else:
                live = self.live_engines[sym]
                mres = live.book.match_order(
                    Side.SELL, exec_otype, p_cents, req.quantity,
                    owner="USER", user_order_id=f"SH_{uuid.uuid4().hex[:8]}",
                )
                t_str = self._current_time_str(sym)

            if mres.filled_qty <= 0:
                raise ValueError(f"融券卖出未成交（对手盘价格/深度不足，建议调整报单价或使用 BEST_5_IOC）")

            tot_amt = sum(from_cents(f.price_cents) * f.quantity for f in mres.fills)
            avg_p = round(tot_amt / mres.filled_qty, 4)
            sim_clk_s = self.sim_engines[sym].sim_clock if sym in self.sim_engines else datetime.now(CST)
            gross, fee, net_froz, sp = self.account.record_short_sell(
                sym,
                meta.name,
                mres.filled_qty,
                avg_p,
                source=req.source,
                time_str_override=t_str,
                sim_date=sim_clk_s.strftime("%Y-%m-%d"),
                sim_time=sim_clk_s.strftime("%Y-%m-%d %H:%M"),
            )
            ms1 = self.get_margin_status()
            msg = (
                f"融券卖出成交 {mres.filled_qty}股 @ ¥{avg_p:.2f}（成交额 ¥{gross:,.2f}，税费 ¥{fee:.2f}），"
                f"所得 ¥{net_froz:,.2f} 已锁定为融券专用冻结金"
            )
            self.hub.emit(
                "SHORT_SELL_EXECUTED",
                msg,
                symbol=sym,
                source=req.source,
                payload={"filled_qty": mres.filled_qty, "avg_price": avg_p, "frozen_proceeds": net_froz},
                time_str=t_str,
            )
            self._save_state(force=True)

        await self._broadcast_state_frame(include_account=True)
        return ShortActionResponse(
            action="SHORT_SELL",
            symbol=sym,
            name=meta.name,
            requested_qty=req.quantity,
            filled_qty=mres.filled_qty,
            avg_fill_price=avg_p,
            gross_amount_rmb=gross,
            total_fee_rmb=fee,
            frozen_proceeds_delta_rmb=net_froz,
            realized_pnl_rmb=0.0,
            remaining_short_qty=sp.short_qty,
            margin_status=ms1,
            message=msg,
        )

    async def buy_to_cover_async(self, req: BuyToCoverRequest) -> ShortActionResponse:
        """
        Authentic Chinese A-Share Buy-to-Cover Securities Lending Repayment (买券还券):
        - Buys shares through real L2 ask book, releases pro-rata frozen short proceeds, and settles exact short PnL.
        """
        meta = await self.ensure_symbol(req.symbol)
        sym = meta.symbol
        sp0 = self.account.short_positions.get(sym)
        if sp0 is None or sp0.short_qty <= 0:
            raise ValueError(f"当前无 {meta.name}({sym}) 融券负债持仓")
        cover_qty = min(req.quantity, sp0.short_qty)
        ok_c, err_c = validate_sell_quantity(meta.board, cover_qty, sp0.short_qty)
        if not ok_c:
            raise ValueError(f"买券还券数量不符合板规：{err_c}")

        async with self._get_symbol_lock(sym):
            snap = self.get_orderbook(sym)
            if snap.is_limit_up or not snap.asks:
                raise ValueError(f"{meta.name}({sym}) 当前涨停封死或无卖盘对手，暂时无法买券还券（逼空风险！）")

            exec_otype = OrderType.LIMIT_IOC if req.price is not None else OrderType.BEST_5_IOC
            p_cents = to_cents(req.price if req.price is not None else snap.limit_up)
            if self.mode == MarketMode.SIM:
                sim = self.sim_engines[sym]
                mres = sim.book.match_order(
                    Side.BUY, exec_otype, p_cents, cover_qty,
                    owner="USER", user_order_id=f"CV_{uuid.uuid4().hex[:8]}",
                )
                if mres.filled_qty > 0:
                    sim.record_user_trade_impact(Side.BUY, mres)
                t_str = sim.sim_time_str
            else:
                live = self.live_engines[sym]
                mres = live.book.match_order(
                    Side.BUY, exec_otype, p_cents, cover_qty,
                    owner="USER", user_order_id=f"CV_{uuid.uuid4().hex[:8]}",
                )
                t_str = self._current_time_str(sym)

            if mres.filled_qty <= 0:
                raise ValueError("买券还券未成交（卖盘深度不足或限价过低）")

            tot_amt = sum(from_cents(f.price_cents) * f.quantity for f in mres.fills)
            avg_p = round(tot_amt / mres.filled_qty, 4)
            sim_clk_c = self.sim_engines[sym].sim_clock if sym in self.sim_engines else datetime.now(CST)
            gross, fee, froz_delta, pnl, sp1 = self.account.record_buy_to_cover(
                sym,
                meta.name,
                mres.filled_qty,
                avg_p,
                source=req.source,
                time_str_override=t_str,
                sim_date=sim_clk_c.strftime("%Y-%m-%d"),
                sim_time=sim_clk_c.strftime("%Y-%m-%d %H:%M"),
            )
            ms1 = self.get_margin_status()
            msg = (
                f"买券还券成交 {mres.filled_qty}股 @ ¥{avg_p:.2f}（耗资 ¥{gross:,.2f}，费用 ¥{fee:.2f}），"
                f"实现空头净盈亏 ¥{pnl:+,.2f}，剩余融券负债 {sp1.short_qty}股"
            )
            self.hub.emit(
                "BUY_TO_COVER_EXECUTED",
                msg,
                symbol=sym,
                source=req.source,
                payload={"filled_qty": mres.filled_qty, "avg_price": avg_p, "realized_pnl": pnl, "remaining_short_qty": sp1.short_qty},
                time_str=t_str,
            )
            self._save_state(force=True)

        await self._broadcast_state_frame(include_account=True)
        return ShortActionResponse(
            action="BUY_TO_COVER",
            symbol=sym,
            name=meta.name,
            requested_qty=cover_qty,
            filled_qty=mres.filled_qty,
            avg_fill_price=avg_p,
            gross_amount_rmb=gross,
            total_fee_rmb=fee,
            frozen_proceeds_delta_rmb=froz_delta,
            realized_pnl_rmb=pnl,
            remaining_short_qty=sp1.short_qty,
            margin_status=ms1,
            message=msg,
        )

    def preview_corporate_action(
        self,
        symbol: str,
        cash_per_10: float,
        bonus_per_10: float,
        holding_period: str = "1M_TO_1Y",
    ) -> CorporateActionPreviewResponse:
        """Pure read-only A-share Ex-Dividend / Ex-Rights & Dividend-Tax preview (zero state mutation)."""
        from backend.engine.rules import calc_price_limits, round_price

        sym = normalize_symbol(symbol)
        meta = self.metas.get(sym)
        name = meta.name if meta else sym
        limit_pct = meta.limit_pct if meta else 0.10
        snap = self.get_orderbook(sym) if sym in self.metas else None
        pre_p = max(0.02, float(snap.last_price) if (snap and snap.last_price > 0) else (float(meta.prev_close) if meta else 10.0))

        cash10 = max(0.0, float(cash_per_10 or 0.0))
        bonus10 = max(0.0, float(bonus_per_10 or 0.0))
        div_per_sh = cash10 / 10.0
        bonus_ratio = bonus10 / 10.0
        ex_p = round_price(max(0.01, (pre_p - div_per_sh) / (1.0 + bonus_ratio)))
        adj = round(ex_p / pre_p, 6)
        ex_gap_pct = round(((ex_p - pre_p) / pre_p) * 100.0, 2)
        new_ld, new_lu = calc_price_limits(ex_p, limit_pct)

        pos = self.account.positions.get(sym)
        has_pos = bool(pos is not None and pos.total_qty > 0)
        qty_before = int(pos.total_qty) if has_pos and pos is not None else 1000
        cost_before = round(float(pos.avg_cost), 4) if has_pos and pos is not None else round(pre_p, 4)
        total_cost_before = round(float(pos.total_cost), 2) if has_pos and pos is not None else round(pre_p * qty_before, 2)

        tax_rate = {"UNDER_1M": 0.20, "1M_TO_1Y": 0.10, "OVER_1Y": 0.0}.get(holding_period, 0.10)
        gross_div = round((qty_before / 10.0) * cash10, 2)
        div_tax = round(gross_div * tax_rate, 2)
        net_div = round(gross_div - div_tax, 2)
        bonus_shares = int(round((qty_before / 10.0) * bonus10))
        qty_after = qty_before + bonus_shares
        cost_after = round(max(0.0, total_cost_before - net_div) / max(1, qty_after), 4)
        div_yield_pct = round((div_per_sh / pre_p) * 100.0, 2)

        mode_hint = f"按当前真实持仓 {qty_before} 股精确预演" if has_pos else f"当前未持有 {name}，以下按假设持仓 1000 股预演（需先买入持仓后方可执行）"
        return CorporateActionPreviewResponse(
            symbol=sym,
            name=name,
            has_position=has_pos,
            preview_shares=qty_before,
            held_shares_after=qty_after,
            pre_ex_price=round(pre_p, 2),
            ex_ref_price=round(ex_p, 2),
            ex_gap_pct=ex_gap_pct,
            new_limit_up=new_lu,
            new_limit_down=new_ld,
            adj_factor=adj,
            tax_rate_pct=round(tax_rate * 100.0, 1),
            dividend_yield_pct=div_yield_pct,
            gross_dividend_rmb=gross_div,
            dividend_tax_rmb=div_tax,
            net_dividend_rmb=net_div,
            bonus_shares_added=bonus_shares,
            avg_cost_before=round(cost_before, 2),
            avg_cost_after=round(cost_after, 2),
            note=mode_hint,
        )

    async def apply_corporate_action(self, symbol: str, cash_per_10: float, bonus_per_10: float, holding_period: str = "1M_TO_1Y"):
        sym = normalize_symbol(symbol)
        res = self.account.apply_corporate_action(sym, cash_per_10, bonus_per_10, holding_period=holding_period)
        # Apply authentic SSE/SZSE ex-right & ex-dividend reference price adjustment + forward-adjusted K-line continuity!
        if self.mode == MarketMode.SIM and sym in self.sim_engines and (cash_per_10 > 0 or bonus_per_10 > 0):
            pre_p, ex_p, adj_f = self.sim_engines[sym].apply_ex_right_dividend(cash_per_10, bonus_per_10)
            res = res.model_copy(
                update={
                    "pre_ex_price": pre_p,
                    "ex_ref_price": ex_p,
                    "adj_factor": adj_f,
                    "note": f"{res.note}；除权除息参考价 ¥{pre_p:.2f} → ¥{ex_p:.2f}（前复权无缝衔接）",
                }
            )
        self.hub.emit(
            "CORPORATE_ACTION",
            res.note,
            symbol=sym,
            source="SYSTEM",
            payload=res.model_dump(),
        )
        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)
        return res

    def _get_symbol_lock(self, sym: str) -> asyncio.Lock:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        entry = self._symbol_locks.get(sym)
        if entry is None or (loop is not None and entry[0] is not loop):
            lock = asyncio.Lock()
            self._symbol_locks[sym] = (loop, lock)
            return lock
        return entry[1]

    def get_microstructure_analytics(self, symbol: str) -> MicrostructureAnalyticsResponse:
        sym = normalize_symbol(symbol)
        snap = self.get_orderbook(sym)
        ticks = self.get_ticks(sym, limit=60)
        meta = self.metas[sym]
        sim = self.sim_engines.get(sym)
        cap_tier = sim._cap_tier() if sim else "MID"
        band_1pct = sim._band_1pct_rmb() if sim else 0.0
        tac = sim.get_orderflow_tactical_state() if sim else {}
        return compute_microstructure_analytics(
            snap=snap,
            ticks=ticks,
            meta=meta,
            cap_tier=cap_tier,
            band_1pct_rmb=band_1pct,
            cvd_divergence=str(tac.get("cvd_divergence", "NEUTRAL")),
            cvd_net_rmb=float(tac.get("cvd_net_rmb", 0.0)),
            active_tactical_play=str(tac.get("active_tactical_play", "NONE")),
        )

    async def get_tactical_orderflow_async(self, symbol: str) -> OrderflowTacticalResponse:
        """Return live main-force tactical playbook & Orderflow-vs-Price CVD Divergence diagnostics."""
        meta = await self.ensure_symbol(symbol)
        sim = self.sim_engines[meta.symbol]
        return OrderflowTacticalResponse(**sim.get_orderflow_tactical_state())

    async def trigger_tactical_play_async(self, req: TriggerTacticalPlayRequest) -> OrderflowTacticalResponse:
        """Manually trigger an authentic A-share main-force tactical playbook (压单吸筹/托单派发/洗盘挖坑/诱多假突破) for realistic orderflow training."""
        meta = await self.ensure_symbol(req.symbol)
        sim = self.sim_engines[meta.symbol]
        sim.trigger_tactical_play(req.play_type, duration_ticks=req.duration_ticks)
        return OrderflowTacticalResponse(**sim.get_orderflow_tactical_state())

    def get_market_tactical_scanner(self, limit: int = 60) -> MarketTacticalScannerResponse:
        """
        Real-Time Full-Pool Main-Force Tactical, CVD Divergence, Spoof/Iceberg & Margin-Crowding Scanner
        (全市场自选池盘口主力吸筹/派发背离、假墙冰山与两融高拥挤扫描器):
        Zero external network calls (<5ms), ranked by composite tactical alert intensity.
        """
        _idx_skip = {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
        div_cn_short = {
            "BULLISH_ABSORPTION": "底背离吸筹",
            "BEARISH_DISTRIBUTION": "顶背离派发",
            "ALIGNED_BULL": "量价齐升",
            "ALIGNED_BEAR": "量价齐跌",
            "NEUTRAL": "量价均衡",
        }
        items: list[TacticalScannerItem] = []
        n_play = 0
        n_bull_abs = 0
        n_bear_dist = 0
        n_spoof_ice = 0
        n_crowd = 0

        for sym in list(self.watchlist):
            if sym in _idx_skip:
                continue
            sim = self.sim_engines.get(sym)
            meta = self.metas.get(sym)
            if not sim or not meta:
                continue
            tf = sim.get_orderflow_tactical_state()
            lp = from_cents(sim.last_price_cents)
            pc = max(0.01, meta.prev_close)
            chg_pct = round(((lp - pc) / pc) * 100.0, 2)

            play_t = str(tf.get("active_tactical_play") or "NONE")
            play_cn = str(tf.get("tactical_play_cn") or "常规多空均衡")
            div_t = str(tf.get("cvd_divergence") or "NEUTRAL")
            div_str = float(tf.get("divergence_strength") or 0.0)
            spoof_act = bool(tf.get("spoof_wall_active"))
            spoof_side = tf.get("spoof_wall_side")
            spoof_lots = int(tf.get("spoof_wall_lots") or 0)
            ice_side = tf.get("iceberg_active_side")
            ice_lots = int(tf.get("iceberg_hidden_lots") or 0)
            mc_score = float(sim.margin_crowding_score)
            mc_lbl = sim.margin_crowding_label

            tags: list[str] = []
            sig = 0.0
            if play_t != "NONE":
                n_play += 1
                sig += 32.0
                tags.append(play_cn)
            if div_t == "BULLISH_ABSORPTION":
                n_bull_abs += 1
                sig += 26.0 + min(20.0, div_str * 0.2)
                tags.append("底背离吸筹")
            elif div_t == "BEARISH_DISTRIBUTION":
                n_bear_dist += 1
                sig += 26.0 + min(20.0, div_str * 0.2)
                tags.append("顶背离派发")
            elif div_t in ("ALIGNED_BULL", "ALIGNED_BEAR"):
                sig += min(14.0, div_str * 0.15)
            if spoof_act:
                sig += 18.0
                tags.append(f"{'买' if spoof_side == 'BUY' else '卖'}假墙{spoof_lots}手")
            if ice_side and ice_lots > 0:
                sig += 16.0
                tags.append(f"{'买' if ice_side == 'BUY' else '卖'}冰山{ice_lots}手")
            if spoof_act or (ice_side and ice_lots > 0):
                n_spoof_ice += 1
            if mc_score >= 48.0:
                n_crowd += 1
                sig += 14.0 + min(18.0, (mc_score - 48.0) * 0.4)
                tags.append(f"两融{mc_score:.0f}")
            if sim.board_state in ("SEALED", "RESEALED", "BROKEN_BATTLE", "BIG_NOODLE_DUMP"):
                sig += 22.0
                tags.append(sim.board_state)
            sig += min(12.0, max(0.0, sim.attention_score - 35.0) * 0.2)

            items.append(
                TacticalScannerItem(
                    symbol=sym,
                    name=meta.name,
                    sector=meta.sector,
                    cap_tier=sim._cap_tier(),
                    last_price=lp,
                    change_pct=chg_pct,
                    active_tactical_play=play_t,
                    tactical_play_cn=play_cn,
                    cvd_divergence=div_t,
                    cvd_divergence_cn=div_cn_short.get(div_t, "量价均衡"),
                    divergence_strength=div_str,
                    inst_cvd_rmb=float(tf.get("inst_cvd_rmb") or 0.0),
                    retail_cvd_rmb=float(tf.get("retail_cvd_rmb") or 0.0),
                    spoof_wall_active=spoof_act,
                    spoof_wall_side=spoof_side,
                    spoof_wall_lots=spoof_lots,
                    iceberg_active_side=ice_side,
                    iceberg_hidden_lots=ice_lots,
                    margin_crowding_score=mc_score,
                    margin_crowding_label=mc_lbl,
                    board_state=sim.board_state,
                    attention_score=sim.attention_score,
                    visibility_label=sim.visibility_label,
                    signal_score=round(min(100.0, sig), 1),
                    signal_tags=tags[:4],
                )
            )

        items.sort(key=lambda x: (x.signal_score, abs(x.change_pct)), reverse=True)
        lim = max(1, min(60, int(limit)))
        top_str = f"，领衔异动：{items[0].name}({' / '.join(items[0].signal_tags) or items[0].cvd_divergence_cn})" if items else ""
        summary = (
            f"已扫描全市场 {len(items)} 只标的：活跃主力战术 {n_play} 只、底背离吸筹 {n_bull_abs} 只、"
            f"顶背离派发 {n_bear_dist} 只、假墙/冰山 {n_spoof_ice} 只、两融偏热/拥挤 {n_crowd} 只{top_str}。"
        )
        return MarketTacticalScannerResponse(
            timestamp=time.time(),
            symbols_scanned=len(items),
            active_playbooks_count=n_play,
            bullish_absorption_count=n_bull_abs,
            bearish_distribution_count=n_bear_dist,
            spoof_or_iceberg_count=n_spoof_ice,
            crowded_margin_count=n_crowd,
            items=items[:lim],
            summary=summary,
        )

    async def get_abnormal_monitor_async(self, symbol: str) -> AbnormalMonitorResponse:
        """Compute authentic A-share 3D/10D/30D regulatory abnormal & severe abnormal fluctuation status."""
        meta = await self.ensure_symbol(symbol)
        bench_sym, _ = benchmark_index_for_board(meta.market, meta.board)
        stock_bars, bench_bars = await asyncio.gather(
            self.get_klines_async(meta.symbol, period="1d"),
            self.feed.fetch_klines(bench_sym, period="1d", count=60),
        )
        snap = self.get_orderbook(meta.symbol)
        return compute_abnormal_monitor(
            meta=meta,
            stock_bars=stock_bars,
            bench_bars=bench_bars,
            current_price=snap.last_price,
        )

    async def get_quant_factors_async(self, symbol: str) -> QuantFactorsResponse:
        """Compute real-time + historical multi-factor quant feature vector for a stock."""
        meta = await self.ensure_symbol(symbol)
        bars = await self.get_klines_async(meta.symbol, period="1d")
        snap = self.get_orderbook(meta.symbol)
        ms = self.get_microstructure_analytics(meta.symbol)
        return compute_quant_factors(meta=meta, bars=bars, snap=snap, ms=ms)

    async def get_chip_profile_async(
        self,
        symbol: str,
        num_bins: int = 40,
        as_of: Optional[str] = None,
    ) -> ChipProfileResponse:
        """Compute authentic A-share Turnover-Decay Chip Distribution (移动筹码分布: 获利盘/均成本/90%集中度/支撑压力峰)."""
        meta = await self.ensure_symbol(symbol)
        bars = await self.get_klines_async(meta.symbol, period="1d")
        snap = self.get_orderbook(meta.symbol)
        ref_price = snap.last_price
        if as_of:
            cutoff = str(as_of).strip()[:10]
            sliced = [b for b in bars if b.time[:10] <= cutoff]
            if sliced:
                bars = sliced
                ref_price = sliced[-1].close
        return compute_chip_distribution(meta=meta, bars=bars, current_price=ref_price, num_bins=num_bins)

    async def get_orderflow_footprint_async(self, symbol: str, limit: int = 200):
        """Compute Intraday Orderflow Footprint (POC / 70% VAH-VAL / Bid-Ask Delta Imbalance / CVD Divergence)."""
        meta = await self.ensure_symbol(symbol)
        snap = self.get_orderbook(meta.symbol)
        ticks = self.get_ticks(meta.symbol, limit=limit)
        intraday = self.get_intraday(meta.symbol)
        return compute_orderflow_footprint(meta=meta, ticks=ticks, intraday=intraday, last_price=snap.last_price)

    async def get_mtf_confluence_async(self, symbol: str):
        """Evaluate 5m / 15m / 60m / 1d multi-timeframe technical alignment & weighted confluence score."""
        meta = await self.ensure_symbol(symbol)
        b5, b15, b60, b1d = await asyncio.gather(
            self.get_klines_async(meta.symbol, period="5m"),
            self.get_klines_async(meta.symbol, period="15m"),
            self.get_klines_async(meta.symbol, period="60m"),
            self.get_klines_async(meta.symbol, period="1d"),
        )
        snap = self.get_orderbook(meta.symbol)
        return compute_mtf_confluence(
            meta=meta,
            bars_by_period={"5m": b5, "15m": b15, "60m": b60, "1d": b1d},
            last_price=snap.last_price,
        )

    async def simulate_execution_schedule_async(self, req: Any):
        """Run Almgren-Chriss Pre-Trade Optimal Execution & Implementation Shortfall comparison across 5 algos."""
        meta = await self.ensure_symbol(req.symbol)
        bars = await self.get_klines_async(meta.symbol, period="1d")
        snap = self.get_orderbook(meta.symbol)
        ms = self.get_microstructure_analytics(meta.symbol)
        return simulate_execution_schedules(meta=meta, snap=snap, ms=ms, bars=bars, req=req.model_copy(update={"symbol": meta.symbol}))

    async def create_alert_rule(self, req: AlertRuleCreateRequest) -> AlertRuleRecord:
        meta = await self.ensure_symbol(req.symbol)
        rec = self.alerts.create_rule(meta.symbol, meta.name, req)
        # Immediately evaluate once in case condition is already met
        self.evaluate_alerts(meta.symbol)
        return self.alerts.rules.get(rec.alert_id, rec)

    def evaluate_alerts(self, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        """Evaluate active alert rules and emit structured ALERT_TRIGGERED audit & webhook events."""
        targets = [normalize_symbol(symbol)] if symbol else list({r.symbol for r in self.alerts.rules.values() if r.status == "ACTIVE"})
        fired_out: list[dict[str, Any]] = []
        for sym in targets:
            if sym not in self.metas:
                continue
            snap = self.get_orderbook(sym)
            need_ms = any(
                r.status == "ACTIVE" and r.symbol == sym and r.metric in ("OBI_L5_GTE", "OBI_L5_LTE", "VPIN_GTE")
                for r in self.alerts.rules.values()
            )
            ms = self.get_microstructure_analytics(sym) if need_ms else None
            hits = self.alerts.evaluate_symbol(snap, ms=ms)
            for rule, obs_val, msg in hits:
                sev = "WARN" if rule.metric in ("LIMIT_UP_SEAL", "LIMIT_DOWN_SEAL", "VPIN_GTE") else "INFO"
                self.hub.emit(
                    "ALERT_TRIGGERED",
                    msg,
                    symbol=sym,
                    source="SYSTEM:ALERT",
                    severity=sev,
                    payload={
                        "alert_id": rule.alert_id,
                        "metric": rule.metric,
                        "threshold": rule.threshold,
                        "observed_value": obs_val,
                    },
                    time_str=snap.sim_time_str,
                )
                fired_out.append({
                    "alert_id": rule.alert_id,
                    "symbol": sym,
                    "metric": rule.metric,
                    "observed_value": obs_val,
                    "message": msg,
                })
        return fired_out

    async def run_portfolio_stress_test_async(
        self,
        shock_pcts: Optional[list[float]] = None,
    ) -> PortfolioStressTestResponse:
        """Compute portfolio Beta vs CSI 300, 1D VaR/CVaR, L2 instant-liquidation slippage & crash stress matrix."""
        acct = self.get_account_snapshot()
        ms_acct = self.get_margin_status()
        held_syms = [p.symbol for p in acct.positions if p.total_qty > 0]
        bar_tasks = [self.get_klines_async(s, period="1d") for s in held_syms]
        bar_tasks.append(self.feed.fetch_klines("sh000300", period="1d", count=90))
        results = await asyncio.gather(*bar_tasks)
        bars_map = {s: b for s, b in zip(held_syms, results[:-1])}
        csi300_bars = results[-1]
        obs = {s: self.get_orderbook(s) for s in held_syms if s in self.metas}
        return compute_portfolio_stress_test(
            account_snap=acct,
            margin_status=ms_acct,
            metas=self.metas,
            orderbooks=obs,
            bars_by_symbol=bars_map,
            csi300_bars=csi300_bars,
            shock_pcts=shock_pcts,
        )

    async def check_margin_liquidation_async(self, req: MarginLiquidationRequest) -> MarginLiquidationResponse:
        """
        Check A-share Margin Maintenance Ratio (<130% default) and either preview (dry_run=True)
        or execute forced liquidation through the real finite-liquidity orderbook + automatic debt repayment.
        """
        ms0 = self.get_margin_status()
        debt0 = ms0.total_liability
        mr0 = ms0.maintenance_ratio_pct
        if debt0 <= 0 or mr0 is None or mr0 >= req.threshold_pct:
            return MarginLiquidationResponse(
                triggered=False,
                dry_run=req.dry_run,
                maintenance_ratio_before_pct=mr0,
                maintenance_ratio_after_pct=mr0,
                debt_before_rmb=debt0,
                debt_after_rmb=debt0,
                message=f"维持担保比例安全（当前 {mr0 if mr0 is not None else '无负债'}% ≥ 强平线 {req.threshold_pct:.0f}%），未触发强平",
            )

        # Solve required debt repayment R such that (Assets - R) / (Liab - R) >= target_ratio
        # => R >= (target * Liab - Assets) / (target - 1)
        t_ratio = max(1.15, req.target_ratio_pct / 100.0)
        needed_repay = max(0.0, (t_ratio * debt0 - ms0.total_assets) / max(0.05, t_ratio - 1.0))
        needed_repay = min(debt0, round(needed_repay * 1.05, 2))  # 5% buffer for fees/slippage

        acct = self.get_account_snapshot()
        sellable = sorted(
            [p for p in acct.positions if p.available_qty >= 100],
            key=lambda p: p.market_value,
            reverse=True,
        )

        # Build liquidation plan
        planned: list[tuple[str, int, float]] = []
        est_cash = self.account.available_cash
        for p in sellable:
            if est_cash >= needed_repay:
                break
            shortfall = needed_repay - est_cash
            px = max(0.01, p.last_price)
            want_lots = min(p.available_qty // 100, max(1, int(shortfall // (px * 100)) + 1))
            if want_lots > 0:
                planned.append((p.symbol, want_lots * 100, px))
                est_cash += want_lots * 100 * px

        if req.dry_run:
            est_repay = min(debt0, round(est_cash, 2))
            est_assets_after = max(0.0, ms0.total_assets - est_repay)
            est_debt_after = max(0.0, debt0 - est_repay)
            est_mr_after = round((est_assets_after / est_debt_after) * 100.0, 2) if est_debt_after > 0 else None
            return MarginLiquidationResponse(
                triggered=True,
                dry_run=True,
                maintenance_ratio_before_pct=mr0,
                maintenance_ratio_after_pct=est_mr_after,
                debt_before_rmb=debt0,
                debt_after_rmb=round(est_debt_after, 2),
                repaid_rmb=est_repay,
                liquidated_orders=[
                    {"symbol": s, "quantity": q, "est_price": px, "status": "DRY_RUN_PLANNED"}
                    for s, q, px in planned
                ],
                message=f"强平预警预演：维持担保比例 {mr0:.1f}% < {req.threshold_pct:.0f}%，计划强平 {len(planned)} 笔持仓并偿还约 ¥{est_repay:,.2f}",
            )

        # Execute real forced-liquidation market sells through the finite-liquidity orderbook!
        exec_orders: list[dict[str, Any]] = []
        for s, q, _ in planned:
            ord_rec = await self.place_order(
                PlaceOrderRequest(
                    symbol=s,
                    side=Side.SELL,
                    order_type=OrderType.MARKET_IOC,
                    quantity=q,
                    source="SYSTEM:MARGIN_CALL",
                    reason=f"维持担保比例 {mr0:.1f}% 跌破 {req.threshold_pct:.0f}% 强平线强制平仓",
                )
            )
            exec_orders.append({
                "symbol": s,
                "order_id": ord_rec.order_id,
                "requested_qty": q,
                "filled_qty": ord_rec.filled_quantity,
                "avg_fill_price": ord_rec.avg_fill_price,
                "status": ord_rec.status.value,
            })

        # Repay margin debt from available cash (up to needed_repay or full debt)
        actual_repay = min(self.account.available_cash, debt0, max(needed_repay, self.account.available_cash * 0.98))
        repaid_done = 0.0
        if actual_repay >= 1.0:
            await self.repay_margin_debt(round(actual_repay, 2))
            repaid_done = round(actual_repay, 2)

        ms1 = self.get_margin_status()
        msg = (
            f"🚨 强制平仓执行完成：维持担保比例 {mr0:.1f}% → "
            f"{f'{ms1.maintenance_ratio_pct:.1f}%' if ms1.maintenance_ratio_pct is not None else '已清偿无负债'}，"
            f"已强平 {len(exec_orders)} 笔并归还负债 ¥{repaid_done:,.2f}"
        )
        self.hub.emit(
            "MARGIN_LIQUIDATION",
            msg,
            symbol=planned[0][0] if planned else "",
            source="SYSTEM:MARGIN_CALL",
            severity="CRITICAL",
            payload={"mr_before": mr0, "mr_after": ms1.maintenance_ratio_pct, "repaid_rmb": repaid_done, "orders": exec_orders},
        )
        return MarginLiquidationResponse(
            triggered=True,
            dry_run=False,
            maintenance_ratio_before_pct=mr0,
            maintenance_ratio_after_pct=ms1.maintenance_ratio_pct,
            debt_before_rmb=debt0,
            debt_after_rmb=ms1.total_liability,
            repaid_rmb=repaid_done,
            liquidated_orders=exec_orders,
            message=msg,
        )

    async def get_financials_async(self, symbol: str) -> CompanyFinancialsResponse:
        """Fetch and cache real F10 corporate financial statements, injecting live/SIM valuation metrics."""
        sym = normalize_symbol(symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        now = time.time()
        f10_dir = Path(__file__).resolve().parent.parent.parent / "data" / "f10_cache"
        disk_path = f10_dir / f"{sym}.json"

        cached = self._financials_cache.get(sym)
        if cached and (now - cached[0]) < 1800.0 and (cached[1].reports or cached[1].annual_reports):
            res = cached[1].model_copy(deep=True)
        else:
            res = await self.feed.fetch_company_financials(sym, name=meta.name)
            # Single clean retry on transient upstream F10 timeout / empty payload
            if not res.reports and not res.annual_reports:
                await asyncio.sleep(0.35)
                retry_res = await self.feed.fetch_company_financials(sym, name=meta.name)
                if retry_res.reports or retry_res.annual_reports or retry_res.profile.org_name:
                    res = retry_res

            if res.reports or res.annual_reports:
                self._financials_cache[sym] = (now, res.model_copy(deep=True))
                if "PYTEST_CURRENT_TEST" not in os.environ and len(res.reports) >= 2:
                    try:
                        f10_dir.mkdir(parents=True, exist_ok=True)
                        disk_path.write_text(res.model_dump_json(), encoding="utf-8")
                    except Exception:
                        pass
            elif cached and (cached[1].reports or cached[1].annual_reports):
                res = cached[1].model_copy(deep=True)
            elif disk_path.exists():
                try:
                    loaded = CompanyFinancialsResponse.model_validate_json(disk_path.read_text(encoding="utf-8"))
                    if loaded.reports or loaded.annual_reports:
                        res = loaded
                        self._financials_cache[sym] = (now, res.model_copy(deep=True))
                except Exception:
                    pass
            elif res.profile.org_name:
                self._financials_cache[sym] = (now, res.model_copy(deep=True))

        # Overlay real-time valuation (scales dynamically with SIM price or reflects LIVE quote!)
        snap = self.get_orderbook(sym)
        live_q = self.live_engines[sym].last_quote if sym in self.live_engines else None
        res.last_price = snap.last_price
        eff_pe = snap.pe_ttm if snap.pe_ttm > 0 else (live_q.pe_ttm if live_q and live_q.pe_ttm > 0 else 0.0)
        eff_pb = snap.pb if snap.pb > 0 else (live_q.pb if live_q and live_q.pb > 0 else 0.0)
        eff_mcap = snap.market_cap_yi if snap.market_cap_yi > 0 else (live_q.market_cap_yi if live_q and live_q.market_cap_yi > 0 else 0.0)
        eff_fcap = snap.float_cap_yi if snap.float_cap_yi > 0 else (live_q.float_cap_yi if live_q and live_q.float_cap_yi > 0 else 0.0)

        # Fundamental statement fallback if live quote lacked PE/PB (e.g. Sina fallback or offline start)
        latest_rep = (res.reports or res.annual_reports or [None])[0]
        if eff_pb <= 0 and snap.last_price > 0 and latest_rep and latest_rep.bps and latest_rep.bps > 0:
            eff_pb = round(snap.last_price / float(latest_rep.bps), 2)
        if eff_pe <= 0 and eff_mcap > 0:
            ttm_np = 0.0
            sq = [r for r in (res.single_quarter_reports or []) if r.net_profit is not None]
            if len(sq) >= 4:
                ttm_np = sum(float(r.net_profit or 0.0) for r in sq[:4])
            elif res.annual_reports and res.annual_reports[0].net_profit is not None:
                ttm_np = float(res.annual_reports[0].net_profit)
            if ttm_np > 0:
                eff_pe = round((eff_mcap * 1e8) / ttm_np, 2)

        if eff_pe > 0:
            res.pe_ttm = eff_pe
        if eff_pb > 0:
            res.pb = eff_pb
        if eff_mcap > 0:
            res.market_cap_yi = eff_mcap
        if eff_fcap > 0:
            res.float_cap_yi = eff_fcap
        # Also self-heal SIM engine's valuation anchors when derived from live quote or statements!
        if sym in self.sim_engines and (eff_pe > 0 or eff_pb > 0):
            self.sim_engines[sym].backfill_live_valuation(
                last_price=snap.last_price,
                pe_ttm=eff_pe,
                pb=eff_pb,
                market_cap_yi=eff_mcap,
                float_cap_yi=eff_fcap,
            )

        # Compute dynamic TTM dividend yield from cash dividends in the most recent active fiscal year
        if snap.last_price > 0 and res.dividends:
            cash_divs = [d for d in res.dividends if d.pretax_bonus_rmb and d.pretax_bonus_rmb > 0 and len(d.report_date) >= 4]
            if cash_divs:
                latest_yr = cash_divs[0].report_date[:4]
                yr_per10 = sum(d.pretax_bonus_rmb or 0.0 for d in cash_divs if d.report_date[:4] == latest_yr)
                if yr_per10 > 0:
                    res.dividend_yield_ttm_pct = round(((yr_per10 / 10.0) / snap.last_price) * 100.0, 2)

        res.health_summary = self._compute_financial_health_summary(res)
        return res

    @staticmethod
    def _compute_financial_health_summary(res: CompanyFinancialsResponse) -> Optional[FinancialHealthSummary]:
        """Compute institutional DuPont ROE decomposition, OCF/NP cashflow quality & 4-pillar F10 health score."""
        latest = res.reports[0] if res.reports else (res.annual_reports[0] if res.annual_reports else None)
        if latest is None:
            return None
        stmt_by_date = {s.report_date: s for s in res.statements if s.report_date}
        stmt = stmt_by_date.get(latest.report_date) or (res.statements[0] if res.statements else None)

        # Annualization factor for partial-year cumulative reports (Q1=4x, H1=2x, Q3=4/3x, FY=1x)
        rdate = latest.report_date or ""
        if rdate.endswith("-03-31"):
            ann_mult = 4.0
        elif rdate.endswith("-06-30"):
            ann_mult = 2.0
        elif rdate.endswith("-09-30"):
            ann_mult = 4.0 / 3.0
        else:
            ann_mult = 1.0

        # 1. DuPont ROE factors: ROE ~= NetMargin * AssetTurnover(Ann) * EquityMultiplier
        net_margin = latest.net_margin_pct
        if net_margin is None and latest.revenue and latest.revenue > 0 and latest.net_profit is not None:
            net_margin = (latest.net_profit / latest.revenue) * 100.0

        eq_mult: Optional[float] = None
        if stmt and stmt.total_assets and stmt.total_equity and stmt.total_assets > 0 and stmt.total_equity > 0:
            eq_mult = stmt.total_assets / stmt.total_equity
        elif latest.debt_ratio_pct is not None and 0.0 <= latest.debt_ratio_pct < 98.0:
            eq_mult = 1.0 / max(0.02, 1.0 - latest.debt_ratio_pct / 100.0)

        asset_turn: Optional[float] = None
        if stmt and stmt.total_assets and stmt.total_assets > 0 and latest.revenue and latest.revenue > 0:
            asset_turn = (latest.revenue * ann_mult) / stmt.total_assets

        roe_implied: Optional[float] = None
        if net_margin is not None and asset_turn is not None and eq_mult is not None:
            roe_implied = net_margin * asset_turn * eq_mult

        # 2. Cashflow quality & balance-sheet cash coverage
        ocf_np: Optional[float] = None
        if stmt and stmt.operating_cashflow is not None and latest.net_profit and latest.net_profit > 0:
            ocf_np = stmt.operating_cashflow / latest.net_profit
        elif latest.ocf_per_share is not None and latest.eps and latest.eps > 0:
            ocf_np = latest.ocf_per_share / latest.eps

        cash_debt: Optional[float] = None
        if stmt and stmt.monetary_funds is not None and stmt.total_liabilities and stmt.total_liabilities > 0:
            cash_debt = stmt.monetary_funds / stmt.total_liabilities

        # 3. 4-pillar institutional financial quality score (0..100)
        is_financial_firm = (
            latest.gross_margin_pct is None
            and latest.debt_ratio_pct is not None
            and latest.debt_ratio_pct >= 75.0
        )
        # Pillar A: Profitability (35 pts)
        is_loss_making = (
            (latest.net_profit is not None and latest.net_profit < 0)
            or (latest.eps is not None and latest.eps < 0)
        )
        is_insolvent = (
            (latest.bps is not None and latest.bps < 0)
            or (stmt is not None and stmt.total_equity is not None and stmt.total_equity < 0)
            or ((not is_financial_firm) and latest.debt_ratio_pct is not None and latest.debt_ratio_pct >= 100.0)
        )
        roe_ann = (latest.roe_pct * ann_mult) if latest.roe_pct is not None else roe_implied
        if roe_ann is not None:
            p_roe = max(0.0, min(22.0, (roe_ann / 18.0) * 22.0))
        elif is_loss_making or is_insolvent:
            p_roe = 0.0
        else:
            p_roe = 10.0
        if latest.gross_margin_pct is not None:
            p_gm = max(0.0, min(13.0, (latest.gross_margin_pct / 45.0) * 13.0))
        elif net_margin is not None:
            p_gm = max(0.0, min(13.0, (net_margin / 25.0) * 13.0))
        else:
            p_gm = 6.5
        prof_pts = p_roe + p_gm

        # Pillar B: Growth momentum (20 pts)
        rev_y = latest.revenue_yoy_pct if latest.revenue_yoy_pct is not None else 0.0
        np_y = latest.net_profit_yoy_pct if latest.net_profit_yoy_pct is not None else 0.0
        grow_pts = (
            max(0.0, min(10.0, 5.0 + (rev_y / 25.0) * 5.0))
            + max(0.0, min(10.0, 5.0 + (np_y / 30.0) * 5.0))
        )

        # Pillar C: Cashflow quality (25 pts)
        if ocf_np is not None:
            if ocf_np >= 1.0:
                cf_pts = min(25.0, 21.0 + min(4.0, (ocf_np - 1.0) * 8.0))
            elif ocf_np >= 0.0:
                cf_pts = 8.0 + ocf_np * 13.0
            else:
                cf_pts = max(0.0, 6.0 + ocf_np * 6.0)
        elif stmt and stmt.operating_cashflow is not None:
            cf_pts = 16.0 if stmt.operating_cashflow > 0 else 5.0
        else:
            cf_pts = 12.5

        # Pillar D: Balance-sheet safety (20 pts)
        debt_r = latest.debt_ratio_pct
        if is_financial_firm:
            safe_pts = 15.0  # Deposit/insurance liabilities are operating funding for banks/brokers
        elif debt_r is not None:
            p_debt = max(0.0, min(12.0, ((85.0 - debt_r) / 55.0) * 12.0))
            p_cash = max(0.0, min(8.0, (cash_debt / 0.65) * 8.0)) if cash_debt is not None else 4.0
            safe_pts = p_debt + p_cash
        else:
            safe_pts = 10.0

        q_score = round(max(0.0, min(100.0, prof_pts + grow_pts + cf_pts + safe_pts)), 1)
        q_grade = "优" if q_score >= 80.0 else ("良" if q_score >= 62.0 else ("中" if q_score >= 45.0 else "弱"))

        highlights: list[str] = []
        risk_flags: list[str] = []
        if is_insolvent:
            bps_hint = f" / BPS ¥{latest.bps:.2f}" if latest.bps is not None else ""
            dr_hint = f"负债率{debt_r:.1f}%" if debt_r is not None else "净资产为负"
            risk_flags.append(f"资不抵债预警 ({dr_hint}{bps_hint})")
        if roe_ann is not None and roe_ann >= 15.0:
            highlights.append(f"高ROE盈利护城河 (年化{roe_ann:.1f}%)")
        elif roe_ann is not None and roe_ann < 0.0:
            risk_flags.append(f"当期盈利承压 (年化ROE {roe_ann:.1f}%)")
        elif is_loss_making:
            np_hint = f"{latest.net_profit / 1e8:.2f}亿" if latest.net_profit is not None else f"EPS {latest.eps:.2f}"
            risk_flags.append(f"当期经营亏损 ({np_hint})")
        if latest.gross_margin_pct is not None and latest.gross_margin_pct >= 45.0:
            highlights.append(f"高毛利壁垒 ({latest.gross_margin_pct:.1f}%)")
        if ocf_np is not None:
            if ocf_np >= 1.0:
                highlights.append(f"盈利含金量优 (净现比 {ocf_np:.2f}x)")
            elif ocf_np < 0.5:
                risk_flags.append(f"回款/现金流偏弱 (净现比 {ocf_np:.2f}x)")
        if rev_y >= 15.0 and np_y >= 15.0:
            highlights.append(f"营收净利双高增 (+{rev_y:.1f}%/+{np_y:.1f}%)")
        elif np_y <= -15.0:
            risk_flags.append(f"归母净利同比下滑 ({np_y:.1f}%)")
        if (not is_financial_firm) and debt_r is not None:
            if debt_r <= 35.0 and (cash_debt is None or cash_debt >= 0.6):
                highlights.append(f"低杠杆现金充裕 (负债率{debt_r:.1f}%)")
            elif debt_r >= 70.0 and not is_insolvent:
                risk_flags.append(f"资产负债率偏高 ({debt_r:.1f}%)")

        return FinancialHealthSummary(
            report_date=rdate,
            dupont_net_margin_pct=round(net_margin, 2) if net_margin is not None else None,
            dupont_asset_turnover=round(asset_turn, 3) if asset_turn is not None else None,
            dupont_equity_multiplier=round(eq_mult, 2) if eq_mult is not None else None,
            dupont_roe_implied_pct=round(roe_implied, 2) if roe_implied is not None else None,
            ocf_to_net_profit_ratio=round(ocf_np, 2) if ocf_np is not None else None,
            cash_to_debt_ratio=round(cash_debt, 2) if cash_debt is not None else None,
            quality_score=q_score,
            quality_grade=q_grade,
            highlights=highlights[:3],
            risk_flags=risk_flags[:3],
        )

    async def get_live_news_async(self, limit: int = 25) -> list[LiveNewsItem]:
        now = time.time()
        if self._news_cache[1] and (now - self._news_cache[0]) < 25.0:
            return self._news_cache[1][:limit]
        fresh = await self.feed.fetch_live_news(limit=max(25, limit))
        if fresh:
            self._news_cache = (now, fresh)
        return self._news_cache[1][:limit]

    async def get_market_breadth_async(self, pool_limit: int = 16) -> MarketBreadthSnapshot:
        now = time.time()
        if self._breadth_cache[1] is not None and (now - self._breadth_cache[0]) < 60.0:
            return self._breadth_cache[1]
        fresh = await self.feed.fetch_market_breadth(pool_limit=pool_limit)
        if fresh.limit_up_count > 0 or fresh.limit_down_count > 0 or self._breadth_cache[1] is None:
            self._breadth_cache = (now, fresh)
        return self._breadth_cache[1] or fresh

    async def get_capital_flow_async(self, symbol: str, days: int = 10) -> CapitalFlowResponse:
        sym = normalize_symbol(symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        now = time.time()
        cached = self._capital_flow_cache.get(sym)
        if cached and (now - cached[0]) < 180.0:
            return cached[1]
        fresh = await self.feed.fetch_capital_flow(sym, name=meta.name, days=days)
        if fresh.history:
            self._capital_flow_cache[sym] = (now, fresh)
        return fresh

    async def get_margin_and_lhb_async(self, symbol: str) -> MarginAndLhbResponse:
        sym = normalize_symbol(symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        now = time.time()
        cached = self._lhb_margin_cache.get(sym)
        if cached and (now - cached[0]) < 300.0:
            return cached[1]
        fresh = await self.feed.fetch_margin_and_lhb(sym, name=meta.name)
        if fresh.margin_history or fresh.dragon_tiger:
            self._lhb_margin_cache[sym] = (now, fresh)
        if fresh.margin_history and sym in self.sim_engines:
            latest_m = fresh.margin_history[0]
            self.sim_engines[sym].calibrate_margin_crowding(
                rz_balance_rmb=latest_m.rz_balance,
                rz_net_buy_rmb=latest_m.rz_net,
                rz_float_ratio_pct=latest_m.rz_float_ratio_pct,
            )
        return fresh

    async def get_sector_flows_async(
        self,
        board_type: str = "INDUSTRY",
        limit: int = 15,
    ) -> SectorFlowsResponse:
        btype = "CONCEPT" if str(board_type).upper() == "CONCEPT" else "INDUSTRY"
        cache_key = f"{btype}:{max(5, min(50, int(limit)))}"
        now = time.time()
        cached = self._sector_flows_cache.get(cache_key)
        if cached and (now - cached[0]) < 120.0:
            return cached[1]
        fresh = await self.feed.fetch_sector_flows(board_type=btype, limit=limit)
        if fresh.top_inflows or fresh.top_outflows:
            self._sector_flows_cache[cache_key] = (now, fresh)
        return fresh

    async def run_screener_async(self, req: ScreenerRequest) -> ScreenerResponse:
        """Multi-factor real-time market & microstructure screener across watchlist or custom universe."""
        if req.symbols:
            universe: list[str] = []
            for raw in req.symbols:
                sym = normalize_symbol(raw)
                if sym not in self.metas:
                    try:
                        await self.ensure_symbol(sym)
                    except Exception:
                        continue
                if sym in self.metas and sym not in universe:
                    universe.append(sym)
        else:
            universe = [
                s for s in self.watchlist
                if not is_market_index_symbol(s, self.metas[s].name if s in self.metas else "")
            ]

        tier_set = {t.upper() for t in req.cap_tiers} if req.cap_tiers else None
        sector_set = {s.strip() for s in req.sectors if s.strip()} if req.sectors else None

        hits: list[ScreenerHit] = []
        for sym in universe:
            meta = self.metas.get(sym)
            if not meta:
                continue
            snap = self.get_orderbook(sym)
            ms = self.get_microstructure_analytics(sym)
            is_lu = snap.limit_up > 0 and snap.last_price >= snap.limit_up - 1e-4
            is_ld = snap.limit_down > 0 and snap.last_price <= snap.limit_down + 1e-4

            if req.min_change_pct is not None and snap.change_pct < req.min_change_pct:
                continue
            if req.max_change_pct is not None and snap.change_pct > req.max_change_pct:
                continue
            if req.min_obi_l5 is not None and ms.obi_l5 < req.min_obi_l5:
                continue
            if req.max_obi_l5 is not None and ms.obi_l5 > req.max_obi_l5:
                continue
            if req.min_turnover_rate is not None and snap.turnover_rate < req.min_turnover_rate:
                continue
            if req.max_turnover_rate is not None and snap.turnover_rate > req.max_turnover_rate:
                continue
            if req.min_pe_ttm is not None and snap.pe_ttm < req.min_pe_ttm:
                continue
            if req.max_pe_ttm is not None and (snap.pe_ttm <= 0 or snap.pe_ttm > req.max_pe_ttm):
                continue
            if req.min_market_cap_yi is not None and snap.market_cap_yi < req.min_market_cap_yi:
                continue
            if req.max_market_cap_yi is not None and snap.market_cap_yi > req.max_market_cap_yi:
                continue
            if req.min_volume_ratio is not None and snap.volume_ratio < req.min_volume_ratio:
                continue
            if req.max_spread_bps is not None and ms.spread_bps > req.max_spread_bps:
                continue
            if tier_set is not None and ms.cap_tier.upper() not in tier_set:
                continue
            if sector_set is not None and meta.sector not in sector_set:
                continue
            if req.only_limit_up and not is_lu:
                continue
            if req.only_limit_down and not is_ld:
                continue

            hits.append(
                ScreenerHit(
                    symbol=sym,
                    code=meta.code,
                    name=meta.name,
                    sector=meta.sector,
                    board=meta.board,
                    cap_tier=ms.cap_tier,
                    last_price=snap.last_price,
                    change_pct=snap.change_pct,
                    turnover_rate=snap.turnover_rate,
                    turnover_amount=snap.total_turnover,
                    volume_ratio=snap.volume_ratio,
                    pe_ttm=snap.pe_ttm,
                    pb=snap.pb,
                    market_cap_yi=snap.market_cap_yi,
                    float_cap_yi=snap.float_cap_yi,
                    obi_l5=ms.obi_l5,
                    spread_bps=ms.spread_bps,
                    vpin_score=ms.vpin_toxicity,
                    band_1pct_rmb=ms.band_1pct_rmb,
                    ask_top5_rmb=ms.ask5_rmb,
                    bid_top5_rmb=ms.bid5_rmb,
                    is_limit_up=is_lu,
                    is_limit_down=is_ld,
                )
            )

        hits.sort(key=lambda h: float(getattr(h, req.sort_by, 0.0) or 0.0), reverse=req.descending)
        return ScreenerResponse(
            universe_size=len(universe),
            matched_count=len(hits),
            hits=hits[: req.limit],
        )

    async def execute_basket_order(self, req: BasketOrderRequest) -> BasketOrderResponse:
        """
        Execute or dry-run a multi-symbol A-share portfolio basket.
        Supports exact share quantities OR target_notional_rmb auto-rounded to A-share board lots,
        cumulative cash pre-checks, atomic all-or-nothing precheck, and basket-level idempotency.
        """
        if not req.dry_run and req.client_basket_id and req.client_basket_id in self._basket_idempotency:
            return self._basket_idempotency[req.client_basket_id]

        basket_id = req.client_basket_id or f"BSK-{uuid.uuid4().hex[:8].upper()}"

        # Ensure all symbols exist first
        for leg in req.legs:
            sym = normalize_symbol(leg.symbol)
            if sym not in self.metas:
                try:
                    await self.ensure_symbol(sym)
                except Exception:
                    pass

        # Phase 1: Resolve quantities and run pre-trade previews (SELL legs evaluated first to credit freed cash,
        # while strictly preserving original caller leg indices in preview_results & final_results!)
        n_legs = len(req.legs)
        resolved_reqs: list[Optional[PlaceOrderRequest]] = [None] * n_legs
        preview_results: list[Optional[BasketLegResult]] = [None] * n_legs
        cumulative_buy_cash = 0.0
        est_sell_release_cash = 0.0
        max_buy_cash = self.account.available_cash
        if self.account.margin_enabled:
            ms_acct = self.get_margin_status()
            max_buy_cash = self.account.available_cash + ms_acct.margin_buying_power

        # Evaluate SELL legs first, then BUY legs, preserving original index placement
        eval_order = [i for i, lg in enumerate(req.legs) if lg.side == Side.SELL] + [
            i for i, lg in enumerate(req.legs) if lg.side != Side.SELL
        ]

        for idx in eval_order:
            leg = req.legs[idx]
            sym = normalize_symbol(leg.symbol)
            if sym not in self.metas:
                preview_results[idx] = BasketLegResult(
                    symbol=sym, side=leg.side, resolved_quantity=0,
                    status="PREVIEW_REJECTED" if req.dry_run else "REJECTED",
                    message=f"未知标的 {sym}",
                )
                continue

            meta = self.metas[sym]
            snap = self.get_orderbook(sym)
            ref_price = leg.price or (
                snap.asks[0].price if (leg.side == Side.BUY and snap.asks)
                else snap.bids[0].price if (leg.side == Side.SELL and snap.bids)
                else snap.last_price
            )

            qty = leg.quantity or 0
            sell_notional_reason = ""
            if qty <= 0 and leg.target_notional_rmb and ref_price > 0:
                raw_shares = int(leg.target_notional_rmb // ref_price)
                if leg.side == Side.SELL:
                    pos = self.account.positions.get(sym)
                    avail_qty = pos.available_qty(self.account.t_plus_1_enabled) if pos else 0
                    if avail_qty <= 0:
                        qty = 0
                        sell_notional_reason = "无可用可卖持仓（或受 T+1 限制当日不可卖出）"
                    elif meta.board == "STAR":
                        if avail_qty < 200:
                            qty = avail_qty  # SSE STAR mandatory odd-lot full clearance
                        elif raw_shares >= avail_qty:
                            qty = avail_qty
                        elif raw_shares >= 200:
                            qty = raw_shares
                        elif raw_shares >= int(avail_qty * 0.7):
                            qty = avail_qty
                        else:
                            qty = 0
                            sell_notional_reason = f"目标卖出金额不足科创板最小200股单位（参考价 ¥{ref_price:.2f}）"
                    else:
                        if avail_qty < 100:
                            qty = avail_qty  # A-share odd-lot full clearance
                        elif raw_shares >= avail_qty:
                            qty = avail_qty
                        else:
                            qty = min(avail_qty, (raw_shares // 100) * 100)
                else:
                    if meta.board == "STAR":
                        qty = raw_shares if raw_shares >= 200 else 0
                    else:
                        qty = (raw_shares // 100) * 100

            if qty <= 0:
                if sell_notional_reason:
                    zero_msg = sell_notional_reason
                elif meta.board == "STAR":
                    zero_msg = f"目标金额不足科创板最小200股交易单位（参考价 ¥{ref_price:.2f}，至少需 ¥{ref_price * 200:,.0f}）"
                else:
                    zero_msg = f"目标金额不足1手最小交易单位（参考价 ¥{ref_price:.2f}）"
                preview_results[idx] = BasketLegResult(
                    symbol=sym, side=leg.side, resolved_quantity=0,
                    status="PREVIEW_REJECTED" if req.dry_run else "REJECTED",
                    message=zero_msg,
                )
                continue

            p_req = PlaceOrderRequest(
                symbol=sym,
                side=leg.side,
                order_type=leg.order_type,
                price=leg.price,
                quantity=qty,
                use_margin=leg.use_margin,
                client_order_id=f"{basket_id}-L{idx}" if (not req.dry_run and req.client_basket_id) else None,
                source=req.source or "BASKET",
                reason=req.reason or f"篮子委托 {basket_id}",
            )
            pv = self.preview_order(p_req)
            if not pv.can_submit:
                # For BUY legs in a SELL+BUY rotation basket, check if freed SELL proceeds cover cash shortfall
                sell_funded_ok = False
                if leg.side == Side.BUY and est_sell_release_cash > 0 and pv.reject_reason and ("资金不足" in pv.reject_reason or "购买力不足" in pv.reject_reason):
                    leg_need = pv.est_amount + pv.est_fee
                    if cumulative_buy_cash + leg_need <= (max_buy_cash + est_sell_release_cash) + 1e-6:
                        sell_funded_ok = True
                if not sell_funded_ok:
                    preview_results[idx] = BasketLegResult(
                        symbol=sym, side=leg.side, resolved_quantity=qty,
                        status="PREVIEW_REJECTED" if req.dry_run else "REJECTED",
                        est_or_actual_amount=pv.est_amount,
                        est_or_actual_slippage_bps=pv.est_slippage_bps,
                        message=pv.reject_reason,
                    )
                    continue

            if leg.side == Side.SELL:
                est_sell_release_cash += max(0.0, pv.est_amount - pv.est_fee)
            else:
                leg_need = pv.est_amount + pv.est_fee
                effective_buy_cap = max_buy_cash + est_sell_release_cash
                if cumulative_buy_cash + leg_need > effective_buy_cap + 1e-6:
                    preview_results[idx] = BasketLegResult(
                        symbol=sym, side=leg.side, resolved_quantity=qty,
                        status="PREVIEW_REJECTED" if req.dry_run else "REJECTED",
                        est_or_actual_amount=pv.est_amount,
                        message=f"篮子累计买入资金不足（累计需 ¥{cumulative_buy_cash + leg_need:,.2f}，含先卖释放后可用上限 ¥{effective_buy_cap:,.2f}）",
                    )
                    continue
                cumulative_buy_cash += leg_need

            resolved_reqs[idx] = p_req
            preview_results[idx] = BasketLegResult(
                symbol=sym,
                side=leg.side,
                resolved_quantity=qty,
                status="PREVIEW_OK",
                filled_qty=pv.immediate_fill_qty,
                avg_fill_price=pv.est_avg_fill_price or pv.price,
                est_or_actual_amount=pv.est_amount,
                est_or_actual_slippage_bps=pv.est_slippage_bps,
                message=pv.liquidity_warning or "预检通过",
            )

        ordered_previews: list[BasketLegResult] = [pr for pr in preview_results if pr is not None]

        def _summarize(results: list[BasketLegResult], is_dry: bool) -> BasketOrderResponse:
            ok_statuses = {"PREVIEW_OK", "SUBMITTED"}
            accepted = sum(1 for r in results if r.status in ok_statuses)
            rejected = len(results) - accepted
            tot_amt = round(sum(r.est_or_actual_amount for r in results if r.status in ok_statuses), 2)
            w_slip = (
                round(
                    sum(r.est_or_actual_slippage_bps * r.est_or_actual_amount for r in results if r.status in ok_statuses)
                    / tot_amt,
                    2,
                )
                if tot_amt > 0
                else 0.0
            )
            return BasketOrderResponse(
                basket_id=basket_id,
                dry_run=is_dry,
                total_legs=len(results),
                accepted_legs=accepted,
                rejected_legs=rejected,
                total_notional_rmb=tot_amt,
                weighted_slippage_bps=w_slip,
                results=results,
            )

        if req.dry_run:
            return _summarize(ordered_previews, True)

        if req.atomic_precheck and any(r is None for r in resolved_reqs):
            aborted: list[BasketLegResult] = []
            for p_req, pr in zip(resolved_reqs, ordered_previews):
                if p_req is None:
                    aborted.append(pr.model_copy(update={"status": "REJECTED"}))
                else:
                    aborted.append(
                        pr.model_copy(
                            update={
                                "status": "SKIPPED",
                                "message": "atomic_precheck 触发：因同篮子其他腿预检失败，整篮未提交",
                            }
                        )
                    )
            return _summarize(aborted, False)

        # Phase 2: Execute valid SELL legs FIRST (freeing cash), then valid BUY legs, preserving original index order
        final_slots: list[Optional[BasketLegResult]] = [None] * n_legs
        for idx in eval_order:
            p_req = resolved_reqs[idx]
            pr = ordered_previews[idx]
            if p_req is None:
                final_slots[idx] = pr.model_copy(update={"status": "REJECTED"})
                continue
            ord_rec = await self.place_order(p_req)
            if ord_rec.status == OrderStatus.REJECTED:
                final_slots[idx] = BasketLegResult(
                    symbol=p_req.symbol,
                    side=p_req.side,
                    resolved_quantity=p_req.quantity,
                    status="REJECTED",
                    order_id=ord_rec.order_id,
                    message=ord_rec.reject_reason or "委托被拒",
                )
            else:
                exec_amt = (
                    round(ord_rec.avg_fill_price * ord_rec.filled_quantity, 2)
                    if ord_rec.filled_quantity > 0
                    else pr.est_or_actual_amount
                )
                final_slots[idx] = BasketLegResult(
                    symbol=p_req.symbol,
                    side=p_req.side,
                    resolved_quantity=p_req.quantity,
                    status="SUBMITTED",
                    order_id=ord_rec.order_id,
                    filled_qty=ord_rec.filled_quantity,
                    avg_fill_price=ord_rec.avg_fill_price or ord_rec.price,
                    est_or_actual_amount=exec_amt,
                    est_or_actual_slippage_bps=ord_rec.slippage_bps,
                    message=f"状态 {ord_rec.status.value}，成交 {ord_rec.filled_quantity}/{ord_rec.quantity} 股",
                )

        final_results = [fr for fr in final_slots if fr is not None]
        resp = _summarize(final_results, False)
        if req.client_basket_id:
            self._basket_idempotency[req.client_basket_id] = resp
        return resp

    # ---------- Order Validation, Price Cage & Execution ----------

    def _resolve_order_prices(
        self,
        sym: str,
        side: Side,
        order_type: OrderType,
        req_price: Optional[float],
    ) -> tuple[Optional[int], float]:
        meta = self.metas[sym]
        snap = self.get_orderbook(sym)

        if order_type in (OrderType.MARKET_IOC, OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT):
            if side == Side.BUY:
                if order_type in (OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT) and snap.asks:
                    freeze_p = snap.asks[min(4, len(snap.asks) - 1)].price
                else:
                    freeze_p = snap.limit_up
                return (to_cents(req_price) if req_price else None), freeze_p
            else:
                freeze_p = snap.bids[0].price if snap.bids else snap.last_price
                return (to_cents(req_price) if req_price else None), freeze_p

        p = round_price(req_price) if (req_price is not None and req_price > 0) else snap.last_price
        return to_cents(p), p

    def _check_price_cage(self, sym: str, side: Side, order_type: OrderType, disp_price: float) -> Optional[str]:
        """Enforce Comprehensive Registration System 2% Price Cage during continuous trading."""
        if not self.price_cage_enabled:
            return None
        if order_type in (OrderType.MARKET_IOC, OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT):
            return None
        snap = self.get_orderbook(sym)
        if is_call_auction_phase(snap.session_phase):
            return None  # Price cage applies only during continuous trading!
        if side == Side.BUY and snap.buy_cage_max > 0 and disp_price > snap.buy_cage_max + 1e-6:
            return (
                f"2% 价格笼子废单：买入价 ¥{disp_price:.2f} 超过连续竞价有效上限 ¥{snap.buy_cage_max:.2f}"
                f"（基准价+2%或+0.10元；可在仿真设置中关闭价格笼子）"
            )
        if side == Side.SELL and snap.sell_cage_min > 0 and disp_price < snap.sell_cage_min - 1e-6:
            return (
                f"2% 价格笼子废单：卖出价 ¥{disp_price:.2f} 低于连续竞价有效下限 ¥{snap.sell_cage_min:.2f}"
                f"（基准价-2%或-0.10元；可在仿真设置中关闭价格笼子）"
            )
        return None

    def _check_risk_guardrails(self, sym: str, side: Side, disp_price: float, quantity: int) -> Optional[str]:
        """Institutional portfolio risk guardrails (single-stock cap & daily loss circuit breaker for new BUYs)."""
        if not self.risk_enabled or side != Side.BUY:
            return None
        acct = self.get_account_snapshot()
        if acct.day_pnl_pct <= -self.max_daily_loss_pct:
            return (
                f"机构风控熔断：当日亏损 {acct.day_pnl_pct:.2f}% 已触发日内回撤上限 (-{self.max_daily_loss_pct:.1f}%)，"
                f"禁止新开买仓（仍允许卖出平仓）！"
            )
        if acct.total_equity > 0:
            existing_pos = next((p for p in acct.positions if p.symbol == sym), None)
            existing_mv = existing_pos.market_value if existing_pos else 0.0
            projected_mv = existing_mv + disp_price * quantity
            projected_pct = (projected_mv / acct.total_equity) * 100.0
            if projected_pct > self.max_single_position_pct + 1e-6:
                return (
                    f"机构风控拦截：买入后单票仓位将达 {projected_pct:.1f}%，超过单票上限 {self.max_single_position_pct:.0f}%"
                    f"（可在「仿真设置」调整或关闭机构风控护栏）"
                )
        return None

    def preview_order(self, req: PlaceOrderRequest) -> OrderPreviewResponse:
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=req.price or 0.0, can_submit=False, reject_reason=f"未知股票代码 {sym}",
            )
        meta = self.metas[sym]
        if is_market_index_symbol(sym, meta.name):
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=req.price or 0.0, can_submit=False,
                reject_reason=f"指数标的（{meta.name}）不可直接买卖交易，请切换至个股或对应ETF",
            )
        snap = self.get_orderbook(sym)
        lim_c, freeze_p = self._resolve_order_prices(sym, req.side, req.order_type, req.price)
        disp_price = from_cents(lim_c) if lim_c is not None else freeze_p

        if self.mode == MarketMode.LIVE and not self.allow_live_after_hours:
            st = get_cn_market_status()
            if st != "LIVE_TRADING":
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False,
                    reject_reason=f"当前实盘休市({st})，可切换「仿真盘」或开启休市快照演练",
                )

        if self.mode == MarketMode.SIM and snap.session_phase == SessionPhase.CLOSED:
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False, reject_reason="当前已收盘(15:00)，请点击「切次日」或跳转交易时段",
            )

        if self.mode == MarketMode.SIM and snap.session_phase == SessionPhase.AFTER_HOURS_FIXED:
            if not supports_after_hours_fixed(meta.board):
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False, reject_reason="15:05-15:30 盘后定价交易仅支持科创板(688)与创业板(300/301)",
                )
            if req.order_type != OrderType.LIMIT:
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False, reject_reason="盘后定价交易阶段仅支持限价固定价格申报 (LIMIT)",
                )

        if self.mode == MarketMode.SIM and is_call_auction_phase(snap.session_phase) and req.order_type != OrderType.LIMIT:
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False, reject_reason="集合竞价阶段仅支持普通限价委托 (LIMIT)",
            )

        if lim_c is not None and (lim_c < to_cents(snap.limit_down) or lim_c > to_cents(snap.limit_up)):
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False,
                reject_reason=f"委托价 {disp_price:.2f} 超出涨跌停 [{snap.limit_down:.2f}, {snap.limit_up:.2f}]",
            )

        cage_err = (
            ""
            if (self.mode == MarketMode.SIM and snap.session_phase == SessionPhase.AFTER_HOURS_FIXED)
            else self._check_price_cage(sym, req.side, req.order_type, disp_price)
        )
        if cage_err:
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False, reject_reason=cage_err,
            )

        risk_err = self._check_risk_guardrails(sym, req.side, disp_price, req.quantity)
        if risk_err:
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False, reject_reason=risk_err,
            )

        surv_err = self.surveillance.check_pre_trade(sym, meta.name, req.side, disp_price * req.quantity)
        if surv_err:
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False, reject_reason=surv_err,
            )

        if req.side == Side.BUY:
            ok_q, err_q = validate_buy_quantity(meta.board, req.quantity)
            if not ok_q:
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False, reject_reason=err_q,
                )
            est_amt = freeze_p * req.quantity
            c, s, t = calc_fees(Side.BUY, est_amt, self.account.fee_config)
            need = round(est_amt + c + s + t, 2)
            avail_power = self.account.available_cash
            if req.use_margin:
                if meta.board == "ST" or "ST" in meta.name.upper():
                    return OrderPreviewResponse(
                        symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                        price=disp_price, can_submit=False,
                        reject_reason=f"{meta.name}({sym}) 为风险警示(ST/*ST)标的，依据沪深交易所两融细则禁止融资买入",
                    )
                if not self.account.margin_enabled:
                    return OrderPreviewResponse(
                        symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                        price=disp_price, can_submit=False,
                        reject_reason="两融权限未开启：请先在右侧「监管→两融」开启融资融券权限",
                    )
                ms_pv = self.account.get_margin_status(self._latest_price_map())
                if ms_pv.risk_status == "LIQUIDATION_130":
                    return OrderPreviewResponse(
                        symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                        price=disp_price, can_submit=False,
                        reject_reason=f"维持担保比例 {ms_pv.maintenance_ratio_pct:.1f}% < 130% 强平线，禁止新增融资买入！",
                    )
                avail_power += ms_pv.margin_buying_power
            if avail_power + 1e-6 < need:
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False,
                    reject_reason=f"可用购买力不足：需 ¥{need:,.2f}，当前可用 ¥{avail_power:,.2f}",
                )
        else:
            pos = self.account.positions.get(sym)
            avail = pos.available_qty(self.account.t_plus_1_enabled) if pos else 0
            if req.quantity > avail:
                msg = (
                    f"T+1限制：今日买入不可卖出（可卖仅 {avail} 股）"
                    if (pos and self.account.t_plus_1_enabled and pos.today_bought_qty > 0)
                    else f"可卖股数不足：当前可卖 {avail} 股"
                )
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False, reject_reason=msg,
                )
            ok_sq, err_sq = validate_sell_quantity(meta.board, req.quantity, avail)
            if not ok_sq:
                return OrderPreviewResponse(
                    symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                    price=disp_price, can_submit=False, reject_reason=err_sq,
                )

        # Call auction preview
        if self.mode == MarketMode.SIM and is_call_auction_phase(snap.session_phase):
            est_amt = round(disp_price * req.quantity, 2)
            c, s, t = calc_fees(req.side, est_amt, self.account.fee_config)
            lock_note = "（当前处于不可撤单集合竞价时段！）" if not snap.can_cancel_now else "（09:20前可撤单）"
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=True, immediate_fill_qty=0, unfilled_qty=req.quantity,
                resting_qty=req.quantity, est_amount=est_amt, est_fee=round(c + s + t, 2),
                liquidity_warning=f"集合竞价申报：将在统一撮合时按最大成交量价成交{lock_note}",
            )

        eff_stp = req.stp_mode or self.default_stp_mode
        if self.mode == MarketMode.LIVE:
            pv = self.live_engines[sym].preview_match(req.side, req.order_type, lim_c, req.quantity)
        else:
            pv = self.sim_engines[sym].book.preview_match(req.side, req.order_type, lim_c, req.quantity, stp_mode=eff_stp)

        if pv.get("self_trade"):
            return OrderPreviewResponse(
                symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
                price=disp_price, can_submit=False,
                reject_reason=f"自成交拦截：对手盘 {pv['self_trade_price']:.2f} 存在您自己的挂单",
            )

        imm = pv["immediate_fill_qty"]
        resting = pv["resting_qty"]
        cancelled = pv["cancelled_qty"]
        avg_p = pv["est_avg_price"]
        bench = pv["benchmark_price"]
        slip_bps = 0.0
        if imm > 0 and bench > 0:
            diff = (avg_p - bench) if req.side == Side.BUY else (bench - avg_p)
            slip_bps = round((diff / bench) * 10_000.0, 2)

        est_amt = round((avg_p if imm > 0 else disp_price) * req.quantity, 2)
        c, s, t = calc_fees(req.side, est_amt, self.account.fee_config)
        est_fee = round(c + s + t, 2)

        warning = ""
        opp_label = "卖盘" if req.side == Side.BUY else "买盘"
        if imm == 0 and cancelled > 0:
            warning = f"⚠ {opp_label}可成交量不足（仅 {pv['available_opposing_qty'] // 100}手），该笔委托将 0 成交并直接撤单！"
        elif imm < req.quantity and resting > 0 and imm > 0:
            warning = (
                f"⚠ {opp_label}明盘深度不足：预计即时吃单 {imm // 100}手（扫穿 {len(pv['level_breakdown'])} 档），"
                f"余量 {resting // 100}手挂单排队（队前 {pv['est_queue_ahead'] // 100}手）"
            )
        elif imm < req.quantity and cancelled > 0:
            warning = f"⚠ {opp_label}深度不足：最多成交 {imm // 100}手，剩余 {cancelled // 100}手将自动撤单！"
        elif imm == 0 and resting > 0:
            ice_msg = f"（冰山单隐藏大单）" if req.order_type == OrderType.ICEBERG else ""
            warning = f"挂单排队{ice_msg}：将排在 ¥{disp_price:.2f} 队列第 {pv['est_queue_ahead'] // 100} 手之后"
        elif len(pv["level_breakdown"]) >= 2:
            warning = f"大单扫盘提示：预计扫穿 {len(pv['level_breakdown'])} 档盘口，预估滑点 {slip_bps:+.1f} bps"
        if self.latency_ms > 0:
            warning = (warning + f" | 通道延迟 {self.latency_ms}ms").strip(" |")

        # Pure read-only SSE/SZSE exchange surveillance pre-trade risk preview!
        lv_bk = pv["level_breakdown"]
        levels_cleared = sum(1 for item in lv_bk if item.get("depleted"))
        opp_tot_qty = snap.total_ask_volume if req.side == Side.BUY else snap.total_bid_volume
        emptied_book = imm > 0 and opp_tot_qty > 0 and imm >= opp_tot_qty
        worst_p = pv["est_worst_price"] if imm > 0 else disp_price
        ref_lp = snap.last_price if snap.last_price > 0 else (bench if bench > 0 else disp_price)
        est_imp_pct = (((worst_p - ref_lp) / ref_lp) * 100.0) if (imm > 0 and ref_lp > 0 and worst_p > 0) else 0.0
        sim_eng = self.sim_engines.get(sym)
        sim_h = sim_eng.sim_clock.hour if (self.mode == MarketMode.SIM and sim_eng) else 10
        sim_m = sim_eng.sim_clock.minute if (self.mode == MarketMode.SIM and sim_eng) else 0
        filled_notional = round(avg_p * imm, 2) if imm > 0 else 0.0
        surv_lvl, surv_warn, rec_algo = self.surveillance.evaluate_pre_trade_risk(
            symbol=sym,
            name=meta.name,
            side=req.side,
            notional_rmb=est_amt,
            filled_notional_rmb=filled_notional,
            levels_cleared=max(levels_cleared, len(lv_bk) if imm > 0 else 0),
            emptied_book=emptied_book,
            price_impact_pct=est_imp_pct,
            sim_hour=sim_h,
            sim_minute=sim_m,
        )

        return OrderPreviewResponse(
            symbol=sym, side=req.side, order_type=req.order_type, requested_qty=req.quantity,
            price=disp_price, can_submit=True, immediate_fill_qty=imm, unfilled_qty=req.quantity - imm,
            resting_qty=resting, cancelled_qty=cancelled, est_avg_fill_price=avg_p,
            est_worst_fill_price=pv["est_worst_price"], est_slippage_bps=slip_bps,
            est_amount=est_amt, est_fee=est_fee, est_queue_ahead=pv["est_queue_ahead"],
            available_opposing_qty=pv["available_opposing_qty"], liquidity_warning=warning,
            level_breakdown=lv_bk,
            surveillance_risk_level=surv_lvl,  # type: ignore[arg-type]
            surveillance_warning=surv_warn,
            recommend_algo=rec_algo,
        )

    async def place_order(self, req: PlaceOrderRequest) -> OrderRecord:
        if req.client_order_id and req.client_order_id in self._idempotency_map:
            existing_oid = self._idempotency_map[req.client_order_id]
            existing = self.account.orders.get(existing_oid)
            if existing is not None:
                return existing

        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        snap = self.get_orderbook(sym)
        t_str = self._current_time_str(sym)
        lim_c, freeze_p = self._resolve_order_prices(sym, req.side, req.order_type, req.price)
        disp_price = from_cents(lim_c) if lim_c is not None else freeze_p

        def _reject(msg: str, is_risk: bool = False) -> OrderRecord:
            rec = self.account.create_order_record(
                sym, meta.name, req.side, req.order_type, disp_price, req.quantity, 0.0,
                req.source, req.reason, display_quantity=req.display_quantity,
                latency_ms=self.latency_ms, time_str_override=t_str,
            )
            self.account.release_unfilled(rec, OrderStatus.REJECTED, msg)
            self._log_if_model(rec)
            self.hub.emit(
                "RISK_BREACH" if is_risk else "ORDER_REJECTED",
                f"{meta.name}({sym}) {req.side.value} {req.quantity}股 拒单：{msg}",
                symbol=sym,
                source=req.source,
                severity="WARN" if is_risk else "INFO",
                payload={"order_id": rec.order_id, "reason": msg, "side": req.side.value, "quantity": req.quantity},
                time_str=t_str,
            )
            return rec

        if is_market_index_symbol(sym, meta.name):
            return _reject(f"指数标的（{meta.name}）不可直接买卖交易，请切换至个股或对应ETF")

        if self.mode == MarketMode.LIVE and not self.allow_live_after_hours:
            st = get_cn_market_status()
            if st != "LIVE_TRADING":
                return _reject(f"当前实盘休市({st})，不可实盘撮合。请切换「仿真盘」或开启休市按快照演练")

        if self.mode == MarketMode.SIM and snap.session_phase == SessionPhase.CLOSED:
            return _reject("当前已日终收盘(15:00)，请点击「切次日」或跳转交易时段")

        if self.mode == MarketMode.SIM and snap.session_phase == SessionPhase.AFTER_HOURS_FIXED:
            if not supports_after_hours_fixed(meta.board):
                return _reject("15:05-15:30 盘后定价交易仅支持科创板(688)与创业板(300/301)")
            if req.order_type != OrderType.LIMIT:
                return _reject("盘后定价交易阶段仅支持普通限价申报 (LIMIT)")

        if self.mode == MarketMode.SIM and is_call_auction_phase(snap.session_phase) and req.order_type != OrderType.LIMIT:
            return _reject("集合竞价阶段仅接受普通限价单 (LIMIT)，不支持市价/冰山单")

        if lim_c is not None and (lim_c < to_cents(snap.limit_down) or lim_c > to_cents(snap.limit_up)):
            return _reject(f"委托价 {disp_price:.2f} 超出涨跌停范围 [{snap.limit_down:.2f}, {snap.limit_up:.2f}]")

        cage_err = (
            ""
            if (self.mode == MarketMode.SIM and snap.session_phase == SessionPhase.AFTER_HOURS_FIXED)
            else self._check_price_cage(sym, req.side, req.order_type, disp_price)
        )
        if cage_err:
            return _reject(cage_err)

        cb_err = await self._check_circuit_breaker(req.side)
        if cb_err:
            return _reject(cb_err, is_risk=True)

        risk_err = self._check_risk_guardrails(sym, req.side, disp_price, req.quantity)
        if risk_err:
            return _reject(risk_err, is_risk=True)

        surv_err = self.surveillance.check_pre_trade(sym, meta.name, req.side, disp_price * req.quantity)
        if surv_err:
            return _reject(surv_err, is_risk=True)
        if self.cb_enabled:
            self._order_timestamps_60s.append(time.time())

        sym_lock = self._get_symbol_lock(sym)
        eff_stp = req.stp_mode or self.default_stp_mode

        async with sym_lock:
            ok, err, frozen_cash = self.account.validate_and_freeze_order(
                sym,
                meta.name,
                req.side,
                req.order_type,
                freeze_p,
                req.quantity,
                board=meta.board,
                use_margin=req.use_margin,
                latest_prices=self._latest_price_map(),
            )
            if not ok:
                return _reject(err)

            # Record pre-latency benchmark price (so latency slippage is genuinely measured!)
            pre_bench = (
                snap.asks[0].price if (req.side == Side.BUY and snap.asks)
                else snap.bids[0].price if (req.side == Side.SELL and snap.bids)
                else disp_price
            )

            order = self.account.create_order_record(
                sym, meta.name, req.side, req.order_type, disp_price, req.quantity, frozen_cash,
                req.source, req.reason, benchmark_price=pre_bench,
                display_quantity=req.display_quantity, latency_ms=self.latency_ms, time_str_override=t_str,
            )
            if req.client_order_id:
                self._idempotency_map[req.client_order_id] = order.order_id
                if len(self._idempotency_map) > 1000:
                    oldest_k = next(iter(self._idempotency_map))
                    self._idempotency_map.pop(oldest_k, None)

        # Simulate realistic exchange network RTT latency OUTSIDE symbol lock (book keeps moving during transit!)
        if self.latency_ms > 0 and not is_call_auction_phase(snap.session_phase):
            order.status = OrderStatus.PENDING_NET
            await asyncio.sleep(self.latency_ms / 1000.0)
            t_str = self._current_time_str(sym)

        async with sym_lock:
            surv_violations: list[SurveillanceViolationEvent] = []
            # Match against LIVE shadow book OR SIM LimitOrderBook (including Call Auction & STP!)
            if self.mode == MarketMode.LIVE:
                match_res = self.live_engines[sym].match_user_order(
                    user_order_id=order.order_id,
                    side=req.side,
                    order_type=req.order_type,
                    limit_price_cents=lim_c,
                    qty=req.quantity,
                )
            else:
                sim = self.sim_engines[sym]
                if sim.session_phase == SessionPhase.AFTER_HOURS_FIXED:
                    assert lim_c is not None
                    match_res = sim.match_after_hours_fixed_order(
                        side=req.side,
                        limit_price_cents=lim_c,
                        qty=req.quantity,
                        user_order_id=order.order_id,
                        agent_type="MODEL" if req.source.startswith("MODEL:") else "USER",
                    )
                elif is_call_auction_phase(sim.session_phase):
                    assert lim_c is not None
                    match_res = sim.book.add_auction_user_order(
                        side=req.side,
                        price_cents=lim_c,
                        qty=req.quantity,
                        user_order_id=order.order_id,
                        agent_type="MODEL" if req.source.startswith("MODEL:") else "USER",
                    )
                else:
                    pre_last_c = sim.last_price_cents
                    match_res = sim.book.match_order(
                        side=req.side,
                        order_type=req.order_type,
                        limit_price_cents=lim_c,
                        qty=req.quantity,
                        owner="USER",
                        user_order_id=order.order_id,
                        agent_type="MODEL" if req.source.startswith("MODEL:") else "USER",
                        display_qty=req.display_quantity,
                        stp_mode=eff_stp,
                    )
                    stp_hit = bool(
                        match_res.stp_cancelled_orders
                        or match_res.stp_decremented_incoming_qty > 0
                        or (match_res.rejected and "自成交" in (match_res.reject_reason or ""))
                    )
                    levels_swept = len({f.price_cents for f in match_res.fills}) if match_res.fills else 0
                    last_fill_c = match_res.fills[-1].price_cents if match_res.fills else pre_last_c
                    l1_intact = bool(
                        match_res.fills
                        and (
                            (req.side == Side.BUY and sim.book.best_ask_cents() == last_fill_c)
                            or (req.side == Side.SELL and sim.book.best_bid_cents() == last_fill_c)
                        )
                    )
                    levels_cleared = max(0, levels_swept - (1 if l1_intact else 0))
                    emptied_book = bool(
                        match_res.filled_qty > 0
                        and (
                            (req.side == Side.BUY and len(sim.book.asks) == 0)
                            or (req.side == Side.SELL and len(sim.book.bids) == 0)
                        )
                    )
                    filled_notional_rmb = sum(from_cents(f.price_cents) * f.quantity for f in match_res.fills)
                    price_impact_pct = (
                        ((last_fill_c - pre_last_c) / max(1.0, float(pre_last_c))) * 100.0
                        if match_res.fills and pre_last_c > 0
                        else 0.0
                    )
                    if not match_res.rejected:
                        if match_res.filled_qty > 0:
                            sim.record_user_trade_impact(req.side, match_res)
                            # Sector Leader Contagion: only genuine multi-level clears or emptied books ripple into siblings!
                            if levels_cleared >= 2 or emptied_book:
                                leader_sector = meta.sector
                                d = 1.0 if req.side == Side.BUY else -1.0
                                strength = min(2.0, 0.5 + 0.35 * max(levels_cleared, 2 if emptied_book else 1))
                                for sib_sym, sib_meta in self.metas.items():
                                    if sib_sym != sym and sib_meta.sector == leader_sector and sib_sym in self.sim_engines:
                                        self.sim_engines[sib_sym].apply_sector_impulse(d, strength, meta.name)
                        if match_res.resting_entry_id is not None:
                            rest_entry = sim.book.entries.get(match_res.resting_entry_id)
                            if rest_entry is not None:
                                sim.on_user_resting_order(
                                    req.side,
                                    rest_entry.price_cents,
                                    rest_entry.visible_qty,
                                    rest_entry.is_iceberg,
                                )
                    surv_violations = self.surveillance.on_order_placed_and_matched(
                        symbol=sym,
                        name=meta.name,
                        side=req.side,
                        notional_rmb=disp_price * req.quantity,
                        filled_notional_rmb=filled_notional_rmb,
                        levels_cleared=levels_cleared,
                        emptied_book=emptied_book,
                        price_impact_pct=price_impact_pct,
                        stock_total_turnover_rmb=sim.total_turnover,
                        sim_hour=sim.sim_clock.hour,
                        sim_minute=sim.sim_clock.minute,
                        stp_triggered=stp_hit,
                        cap_tier=sim._cap_tier(),
                    )

            # Process Self-Trade Prevention (STP) resting cancellations / decrements cleanly
            if match_res.stp_cancelled_orders:
                self.stp_events_count += 1
                stp_ids: list[str] = []
                for resting_oid, dec_qty, fully_gone in match_res.stp_cancelled_orders:
                    r_ord = self.account.orders.get(resting_oid)
                    if r_ord is not None:
                        self.account.decrement_resting_order(
                            r_ord, dec_qty, fully_gone, f"STP({eff_stp})防自成交自动撤减"
                        )
                        stp_ids.append(f"{resting_oid}(-{dec_qty}股)")
                self.hub.emit(
                    "STP_TRIGGERED",
                    f"{meta.name}({sym}) 触发自成交防范 {eff_stp}：已处理对侧自有挂单 {', '.join(stp_ids)}",
                    symbol=sym,
                    source=req.source,
                    severity="WARN",
                    payload={
                        "stp_mode": eff_stp,
                        "incoming_order_id": order.order_id,
                        "cancelled_resting": stp_ids,
                        "decremented_incoming_qty": match_res.stp_decremented_incoming_qty,
                    },
                    time_str=t_str,
                )

            if match_res.rejected:
                if "自成交" in (match_res.reject_reason or ""):
                    self.stp_events_count += 1
                    self.hub.emit(
                        "STP_TRIGGERED",
                        f"{meta.name}({sym}) 自成交防范 REJECT_NEW 拒单：{match_res.reject_reason}",
                        symbol=sym,
                        source=req.source,
                        severity="WARN",
                        payload={"stp_mode": eff_stp, "order_id": order.order_id},
                        time_str=t_str,
                    )
                self.account.release_unfilled(order, OrderStatus.REJECTED, match_res.reject_reason)
                self._log_if_model(order)
                self.hub.emit(
                    "ORDER_REJECTED",
                    f"{meta.name}({sym}) 撮合拒单：{match_res.reject_reason}",
                    symbol=sym,
                    source=req.source,
                    payload={"order_id": order.order_id, "reason": match_res.reject_reason},
                    time_str=t_str,
                )
                if surv_violations:
                    self._emit_surveillance_violations(sym, meta, surv_violations, order=order, t_str=t_str)
                await self._broadcast_state_frame(include_account=True)
                return order

            if order.benchmark_price <= 0:
                order.benchmark_price = from_cents(match_res.benchmark_price_cents) if match_res.benchmark_price_cents else disp_price
            liq_note = match_res.liquidity_note
            if (
                self.mode == MarketMode.SIM
                and match_res.filled_qty == 0
                and match_res.resting_entry_id is not None
                and sym in self.sim_engines
            ):
                sim_e = self.sim_engines[sym]
                if "跌停封死" in liq_note and sim_e.last_price_cents > sim_e.book.limit_down_cents:
                    liq_note = f"买盘暂时空档（现价 ¥{from_cents(sim_e.last_price_cents):.2f} 尚未触及跌停）：委托 {match_res.remaining_qty // 100}手挂于跌停价等待撮合"
                elif "涨停封板" in liq_note and sim_e.last_price_cents < sim_e.book.limit_up_cents:
                    liq_note = f"卖盘暂时空档（现价 ¥{from_cents(sim_e.last_price_cents):.2f} 尚未触及涨停）：委托 {match_res.remaining_qty // 100}手挂于涨停价等待撮合"
            order.liquidity_note = liq_note

            sim_clk_u = self.sim_engines[sym].sim_clock if (self.mode == MarketMode.SIM and sym in self.sim_engines) else datetime.now(CST)
            for f in match_res.fills:
                self.account.apply_fill(
                    order,
                    from_cents(f.price_cents),
                    f.quantity,
                    role="TAKER",
                    time_str_override=t_str,
                    sim_date=sim_clk_u.strftime("%Y-%m-%d"),
                    sim_time=sim_clk_u.strftime("%Y-%m-%d %H:%M"),
                )

            # Release frozen cash/shares corresponding to STP-decremented incoming qty if order also rested
            if match_res.stp_decremented_incoming_qty > 0 and match_res.resting_entry_id is not None:
                self.account.decrement_resting_order(
                    order,
                    match_res.stp_decremented_incoming_qty,
                    False,
                    f"STP({eff_stp})双边核减",
                )

            if match_res.resting_entry_id is not None:
                if match_res.resting_price_cents is not None:
                    order.price = from_cents(match_res.resting_price_cents)
                order.queue_ahead = match_res.queue_ahead
                order.initial_queue_ahead = match_res.queue_ahead
                order.status = OrderStatus.PARTIALLY_FILLED if order.filled_quantity > 0 else OrderStatus.OPEN
            elif match_res.cancelled_qty > 0:
                stp_note = match_res.liquidity_note or (
                    f"STP({eff_stp})防自成交双边核减撤单 {match_res.cancelled_qty}股"
                    if match_res.stp_decremented_incoming_qty > 0
                    else ""
                )
                self.account.release_unfilled(order, OrderStatus.CANCELLED, stp_note)
            elif order.remaining_quantity == 0:
                order.status = OrderStatus.FILLED

            if order.filled_quantity > 0:
                self.hub.emit(
                    "ORDER_FILLED",
                    f"{meta.name}({sym}) {order.side.value} 成交 {order.filled_quantity}股 @ 均价 ¥{order.avg_fill_price:.2f} (滑点 {order.slippage_bps:+.1f}bps)",
                    symbol=sym,
                    source=order.source,
                    payload={
                        "order_id": order.order_id,
                        "side": order.side.value,
                        "filled_qty": order.filled_quantity,
                        "avg_fill_price": order.avg_fill_price,
                        "slippage_bps": order.slippage_bps,
                        "status": order.status.value,
                    },
                    time_str=t_str,
                )
            if req.use_margin and self.account.margin_debt > 0:
                ms_chk = self.account.get_margin_status(self._latest_price_map())
                if ms_chk.risk_status != "SAFE":
                    self.hub.emit(
                        "MARGIN_WARNING",
                        f"两融维持担保比例预警：{ms_chk.maintenance_ratio_pct}% ({ms_chk.risk_status})",
                        symbol=sym,
                        source=order.source,
                        severity="CRITICAL" if ms_chk.risk_status == "LIQUIDATION_130" else "WARN",
                        payload=ms_chk.model_dump(),
                        time_str=t_str,
                    )

            if surv_violations:
                self._emit_surveillance_violations(sym, meta, surv_violations, order=order, t_str=t_str)

            self._log_if_model(order)
            self._save_state(force=(order.filled_quantity > 0))
        await self._broadcast_state_frame(include_account=True)
        return order

    def _emit_surveillance_violations(
        self,
        sym: str,
        meta: StockMeta,
        violations: list[SurveillanceViolationEvent],
        order: Optional[OrderRecord] = None,
        t_str: Optional[str] = None,
    ) -> None:
        sim = self.sim_engines.get(sym)
        for v in violations:
            if sim is not None:
                sim._set_game_event(
                    f"⚖️ 交易所监管·{v.rule_cn}",
                    f"⚖️ [沪深交易所监控] {v.detail} 处理：{v.action_taken}（风险分 {v.total_risk_score:.0f}/100）",
                    ttl=28.0,
                )
                sim._emit_radar_event(
                    "EXCHANGE_SURVEILLANCE",
                    f"监管警示:{v.rule_cn}",
                    "BEAR",
                    f"⚖️ {v.detail} -> {v.action_taken}（风险分 {v.total_risk_score:.0f}）",
                    cooldown_sec=0.0,
                )
            self.hub.emit(
                "EXCHANGE_SURVEILLANCE",
                f"⚖️ {meta.name}({sym}) 触发交易所监控[{v.rule_cn}]：{v.detail} -> {v.action_taken}",
                symbol=sym,
                source=order.source if order else "SYSTEM",
                severity="CRITICAL" if v.severity == "CRITICAL" else "WARN",
                payload=v.model_dump(),
                time_str=t_str or v.time_str,
            )
            if order is not None:
                tag = f"⚖️ [交易所监管] {v.rule_cn}（{v.action_taken}，风险分 {v.total_risk_score:.0f}）"
                order.liquidity_note = f"{order.liquidity_note} | {tag}" if order.liquidity_note else tag

    def _log_if_model(self, order: OrderRecord) -> None:
        if order.source != "HUMAN":
            note = order.reject_reason or order.liquidity_note
            detail = f"{order.order_type.value} {order.quantity // 100}手 @ ¥{order.price:.2f} -> 成 {order.filled_quantity // 100}手"
            if order.reason:
                detail = f"[{order.reason}] {detail}"
            if note:
                detail = f"{detail} | {note}"
            self.account.log_model_action(
                source=order.source,
                action=f"PLACE_{order.side.value}",
                symbol=order.symbol,
                detail=detail,
                status=order.status.value,
                requested_qty=order.quantity,
                filled_qty=order.filled_quantity,
                slippage_bps=order.slippage_bps,
            )

    async def cancel_order(self, order_id: str, source: str = "HUMAN", force: bool = False) -> OrderRecord:
        order = self.account.orders.get(order_id)
        if not order:
            raise KeyError(f"未找到委托单: {order_id}")
        if order.status not in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED, OrderStatus.NEW):
            return order

        sym = order.symbol
        async with self._get_symbol_lock(sym):
            if order.status not in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED, OrderStatus.NEW):
                return order
            # Authentic SSE/SZSE Call Auction No-Cancel Lock (09:20-09:25 & 14:57-15:00)!
            if not force and self.mode == MarketMode.SIM:
                phase = self.sim_engines[sym].session_phase
                if not can_cancel_in_phase(phase):
                    raise ValueError(
                        f"交易所拒绝撤单：当前处于 {phase.value}（09:20-09:25 / 14:57-15:00 集合竞价不可撤单时段）！"
                    )

            if self.mode == MarketMode.LIVE:
                self.live_engines[sym].cancel_user_order(order_id)
            else:
                cancelled_entry = self.sim_engines[sym].book.cancel_user_order(order_id)
                if cancelled_entry is not None:
                    self.sim_engines[sym].on_user_cancel_order(
                        cancelled_entry.side,
                        cancelled_entry.price_cents,
                        cancelled_entry.visible_qty,
                    )

            unfilled = order.remaining_quantity
            note = f"已撤单（撤销未成交 {unfilled // 100}手，已成交 {order.filled_quantity // 100}手）"
            self.account.release_unfilled(order, OrderStatus.CANCELLED, note)
            if not force and unfilled > 0 and sym in self.metas:
                meta_c = self.metas[sym]
                snap_c = self.get_orderbook(sym)
                side_lvls = snap_c.bids[:5] if order.side == Side.BUY else snap_c.asks[:5]
                top5_rmb = sum(l.price * l.volume for l in side_lvls) + unfilled * order.price
                at_lim = (
                    abs(order.price - snap_c.limit_up) < 0.005
                    or abs(order.price - snap_c.limit_down) < 0.005
                )
                c_viols = self.surveillance.on_order_cancelled(
                    symbol=sym,
                    name=meta_c.name,
                    side=order.side,
                    cancelled_notional_rmb=unfilled * order.price,
                    order_age_sec=max(0.0, time.time() - order.created_at),
                    top5_side_rmb=top5_rmb,
                    at_limit_price=at_lim,
                )
                if c_viols:
                    self._emit_surveillance_violations(sym, meta_c, c_viols, order=order, t_str=self._current_time_str(sym))
            if source != "HUMAN" or order.source != "HUMAN":
                self.account.log_model_action(
                    source=source if source != "HUMAN" else order.source,
                    action="CANCEL_ORDER",
                    symbol=sym,
                    detail=f"撤单 {order_id}：{note}",
                    status="CANCELLED",
                    requested_qty=order.quantity,
                    filled_qty=order.filled_quantity,
                )
            self._save_state()
        await self._broadcast_state_frame(include_account=True)
        return order

    async def cancel_all_open_orders(self, symbol: Optional[str] = None, force: bool = False) -> list[OrderRecord]:
        cancelled: list[OrderRecord] = []
        for o in self.account.get_orders(active_only=True, symbol=symbol):
            try:
                cancelled.append(await self.cancel_order(o.order_id, force=force))
            except ValueError:
                pass
        return cancelled

    async def replace_order(
        self,
        order_id: str,
        new_price: float,
        new_quantity: Optional[int] = None,
        source: str = "HUMAN",
    ) -> OrderRecord:
        """Atomic Cancel-and-Replace (改价撤重报) for interactive chart dragging or model re-pricing."""
        old = self.account.orders.get(order_id)
        if not old:
            raise KeyError(f"未找到委托单: {order_id}")
        if old.status not in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED):
            raise ValueError("仅活动挂单支持改价")
        sym = old.symbol
        snap = self.get_orderbook(sym)
        np = round_price(new_price)
        if np < snap.limit_down or np > snap.limit_up:
            raise ValueError(f"改价 ¥{np:.2f} 超出涨跌停范围 [¥{snap.limit_down:.2f}, ¥{snap.limit_up:.2f}]")
        rem_qty = new_quantity if (new_quantity is not None and new_quantity > 0) else old.remaining_quantity
        if rem_qty <= 0:
            raise ValueError("原委托剩余数量为 0，无法改价")
        await self.cancel_order(order_id, source=source)
        return await self.place_order(
            PlaceOrderRequest(
                symbol=sym,
                side=old.side,
                order_type=OrderType.LIMIT,
                price=np,
                quantity=rem_qty,
                display_quantity=old.display_quantity,
                source=source if source != "HUMAN" else old.source,
                reason=f"图表拖拽改价(原单 {order_id} ¥{old.price:.2f} → ¥{np:.2f})",
            )
        )

    # ---------- Institutional Conditional Orders & TWAP Slicing Engine ----------

    def get_algo_tasks(self, active_only: bool = False) -> list[AlgoTaskRecord]:
        out: list[AlgoTaskRecord] = []
        for tid in self.algo_sequence:
            t = self.algo_tasks.get(tid)
            if t is None:
                continue
            if active_only and t.status != "ACTIVE":
                continue
            out.append(t)
        return out

    @staticmethod
    def _fmt_algo_qty(qty: int, board: str = "MAIN") -> str:
        if board == "STAR" or (qty % 100 != 0):
            return f"{qty}股"
        return f"{qty // 100}手"

    async def create_conditional_order(self, req: CreateConditionalOrderRequest) -> AlgoTaskRecord:
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        if req.side == Side.BUY:
            ok_q, err_q = validate_buy_quantity(meta.board, req.quantity)
            if not ok_q:
                raise ValueError(err_q)

        tid = f"CND_{uuid.uuid4().hex[:8].upper()}"
        op_lbl = "≥" if req.trigger_op == "GTE" else "≤"
        q_lbl = self._fmt_algo_qty(req.quantity, meta.board)
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="CONDITIONAL",
            symbol=sym,
            name=meta.name,
            side=req.side,
            status="ACTIVE",
            trigger_op=req.trigger_op,
            trigger_price=round_price(req.trigger_price),
            order_type=req.order_type,
            limit_price=round_price(req.limit_price) if req.limit_price else None,
            total_quantity=req.quantity,
            slices_total=1,
            slices_done=0,
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"当现价 {op_lbl} ¥{req.trigger_price:.2f} 触发{'买入' if req.side == Side.BUY else '卖出'} {q_lbl}",
            last_message=f"监控中：等待现价 {op_lbl} ¥{req.trigger_price:.2f}",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_twap_order(self, req: CreateTwapRequest) -> AlgoTaskRecord:
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        min_slice = 200 if meta.board == "STAR" else 100
        if meta.board == "STAR":
            if req.total_quantity < 200:
                raise ValueError("科创板 TWAP 拆单总量须 ≥ 200 股")
        elif req.total_quantity < 200 or req.total_quantity % 100 != 0:
            raise ValueError("TWAP 拆单总量须为 >= 200 股且为 100 股（1手）整数倍")
        max_slices = max(1, req.total_quantity // min_slice)
        eff_slices = min(req.slices, max_slices)
        q_lbl = self._fmt_algo_qty(req.total_quantity, meta.board)

        tid = f"TWAP_{uuid.uuid4().hex[:8].upper()}"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="TWAP",
            symbol=sym,
            name=meta.name,
            side=req.side,
            status="ACTIVE",
            order_type=req.order_type,
            limit_price=round_price(req.limit_price) if req.limit_price else None,
            total_quantity=req.total_quantity,
            slices_total=eff_slices,
            slices_done=0,
            interval_sec=req.interval_sec,
            next_run_at=time.time(),  # Execute Slice 1 on the very next cycle!
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"TWAP拆单：{q_lbl} 拆为 {eff_slices} 片（每 {req.interval_sec:.1f}s）",
            last_message=f"已启动：准备执行第 1/{eff_slices} 片",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_oco_order(self, req: CreateOcoOrderRequest) -> list[AlgoTaskRecord]:
        """Create a linked One-Cancels-Other (OCO) Take-Profit + Stop-Loss sell bracket."""
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        tp = round_price(req.take_profit_price)
        sl = round_price(req.stop_loss_price)
        if tp <= sl:
            raise ValueError(f"OCO 止盈价 (¥{tp:.2f}) 必须严格高于止损价 (¥{sl:.2f})")

        gid = f"OCO_{uuid.uuid4().hex[:6].upper()}"
        t_str = self._current_time_str(sym)
        now = time.time()

        tp_tid = f"{gid}_TP"
        sl_tid = f"{gid}_SL"
        tp_rec = AlgoTaskRecord(
            task_id=tp_tid,
            kind="CONDITIONAL",
            symbol=sym,
            name=meta.name,
            side=Side.SELL,
            status="ACTIVE",
            trigger_op="GTE",
            trigger_price=tp,
            oco_group_id=gid,
            order_type=req.order_type,
            total_quantity=req.quantity,
            slices_total=1,
            created_at=now,
            time_str=t_str,
            source=req.source,
            note=req.note or f"[{gid}] OCO止盈：≥ ¥{tp:.2f} 卖出 {req.quantity // 100}手",
            last_message=f"OCO止盈监听中（≥ ¥{tp:.2f} 触发，与止损双向联动）",
        )
        sl_rec = AlgoTaskRecord(
            task_id=sl_tid,
            kind="CONDITIONAL",
            symbol=sym,
            name=meta.name,
            side=Side.SELL,
            status="ACTIVE",
            trigger_op="LTE",
            trigger_price=sl,
            oco_group_id=gid,
            order_type=req.order_type,
            total_quantity=req.quantity,
            slices_total=1,
            created_at=now,
            time_str=t_str,
            source=req.source,
            note=req.note or f"[{gid}] OCO止损：≤ ¥{sl:.2f} 卖出 {req.quantity // 100}手",
            last_message=f"OCO止损监听中（≤ ¥{sl:.2f} 触发，与止盈双向联动）",
        )
        self.algo_tasks[sl_tid] = sl_rec
        self.algo_tasks[tp_tid] = tp_rec
        self.algo_sequence.insert(0, sl_tid)
        self.algo_sequence.insert(0, tp_tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return [tp_rec, sl_rec]

    async def create_pov_order(self, req: CreatePovRequest) -> AlgoTaskRecord:
        """Create institutional Percentage-of-Volume (POV 按市场成交量占比跟单) execution algorithm."""
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        if req.side == Side.BUY:
            ok_q, err_q = validate_buy_quantity(meta.board, req.quantity if hasattr(req, "quantity") else req.total_quantity)
            if not ok_q:
                raise ValueError(err_q)

        snap = self.get_orderbook(sym)
        tid = f"POV_{uuid.uuid4().hex[:8].upper()}"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="POV",
            symbol=sym,
            name=meta.name,
            side=req.side,
            status="ACTIVE",
            participation_rate_pct=float(req.participation_rate_pct),
            last_market_vol_shares=max(0, snap.total_volume_lots * 100),
            max_slice_lots=int(req.max_slice_lots),
            order_type=req.order_type,
            limit_price=round_price(req.limit_price) if req.limit_price else None,
            total_quantity=req.total_quantity,
            slices_total=0,
            slices_done=0,
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"POV {req.participation_rate_pct:.0f}%跟量拆单 · 目标 {req.total_quantity // 100}手（单笔≤{req.max_slice_lots}手）",
            last_message=f"POV 跟量监听中（占比 {req.participation_rate_pct:.0f}% · 待执行 {req.total_quantity // 100}手）",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    def _save_algo_tasks(self) -> None:
        if self.algo_path is None:
            return
        try:
            import json as _json
            self.algo_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "sequence": self.algo_sequence[:120],
                "tasks": [self.algo_tasks[tid].model_dump() for tid in self.algo_sequence[:120] if tid in self.algo_tasks],
            }
            tmp = self.algo_path.with_suffix(".json.tmp")
            tmp.write_text(_json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.algo_path)
        except Exception:
            pass

    def _load_algo_tasks(self) -> None:
        if self.algo_path is None or not self.algo_path.exists():
            return
        try:
            import json as _json
            raw = _json.loads(self.algo_path.read_text(encoding="utf-8"))
            for row in raw.get("tasks", []):
                rec = AlgoTaskRecord(**row)
                self.algo_tasks[rec.task_id] = rec
                if rec.task_id not in self.algo_sequence:
                    self.algo_sequence.append(rec.task_id)
        except Exception:
            pass

    async def create_trailing_stop_order(self, req: CreateTrailingStopRequest) -> AlgoTaskRecord:
        """创建移动追踪止损 / 止盈单（SELL 追踪最高价回撤触发卖出；BUY 追踪最低价反弹触发买入）。"""
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        if req.side == Side.BUY:
            ok_q, err_q = validate_buy_quantity(meta.board, req.quantity)
            if not ok_q:
                raise ValueError(err_q)

        snap = self.get_orderbook(sym)
        cur_p = snap.last_price
        act_p = round_price(req.activation_price) if req.activation_price else None
        activated = True
        if act_p is not None:
            activated = (cur_p >= act_p) if req.side == Side.SELL else (cur_p <= act_p)
        trig_p = (
            round_price(cur_p * (1.0 - req.trail_pct / 100.0))
            if req.side == Side.SELL
            else round_price(cur_p * (1.0 + req.trail_pct / 100.0))
        )
        tid = f"TRL_{uuid.uuid4().hex[:8].upper()}"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="TRAILING_STOP",
            symbol=sym,
            name=meta.name,
            side=req.side,
            status="ACTIVE",
            trigger_op="LTE" if req.side == Side.SELL else "GTE",
            trigger_price=trig_p,
            trail_pct=float(req.trail_pct),
            activation_price=act_p,
            activated=activated,
            extreme_price=cur_p,
            order_type=req.order_type,
            total_quantity=req.quantity,
            slices_total=1,
            slices_done=0,
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"移动追踪{'止盈止损卖' if req.side == Side.SELL else '突破追买'} · 回撤 {req.trail_pct:.2f}% ({req.quantity // 100}手)",
            last_message=(
                f"追踪激活中 · 当前极值 ¥{cur_p:.2f} → 动态触发 ¥{trig_p:.2f}"
                if activated
                else f"等待激活价 ¥{act_p:.2f}（现价 ¥{cur_p:.2f}）"
            ),
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_sniper_order(self, req: CreateSniperRequest) -> AlgoTaskRecord:
        """创建机构级隐身流动性狙击算法 (SNIPER)：完全不留挂单痕迹，仅当对手盘达标价位出现流动性时瞬间 LIMIT_IOC 狙击。"""
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        if req.side == Side.BUY:
            ok_q, err_q = validate_buy_quantity(meta.board, req.total_quantity)
            if not ok_q:
                raise ValueError(err_q)
        now = time.time()
        lim_p = round_price(req.limit_price)
        tid = f"SNP_{uuid.uuid4().hex[:8].upper()}"
        dir_lbl = "≤" if req.side == Side.BUY else "≥"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="SNIPER",
            symbol=sym,
            name=meta.name,
            side=req.side,
            status="ACTIVE",
            order_type=OrderType.LIMIT_IOC,
            limit_price=lim_p,
            total_quantity=req.total_quantity,
            max_slice_lots=req.max_slice_lots,
            min_sweep_lots=req.min_sweep_lots,
            expires_at=now + req.timeout_sec,
            slices_total=max(1, (req.total_quantity // 100 + req.max_slice_lots - 1) // req.max_slice_lots),
            slices_done=0,
            created_at=now,
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"隐身狙击：对手盘 {dir_lbl} ¥{lim_p:.2f} 出现≥{req.min_sweep_lots}手时 LIMIT_IOC 瞬时吃单",
            last_message=f"隐身潜伏中（不留挂单）：等待对手盘 {dir_lbl} ¥{lim_p:.2f}",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_grid_order(self, req: CreateGridRequest) -> AlgoTaskRecord:
        """创建 A 股量化网格交易策略（下跌跨格自动低吸、上涨跨格且 T+1 可卖时自动高抛）。"""
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        if req.upper_price <= req.lower_price + 0.01:
            raise ValueError("网格上沿价必须严格大于下沿价")
        ok_q, err_q = validate_buy_quantity(meta.board, req.shares_per_grid)
        if not ok_q:
            raise ValueError(err_q)

        lo = round_price(req.lower_price)
        hi = round_price(req.upper_price)
        step = round(max(0.01, (hi - lo) / max(2, req.grid_levels - 1)), 4)
        cur_p = self.get_orderbook(sym).last_price
        anchor = round_price(max(lo, min(hi, cur_p))) if cur_p > 0 else round_price((lo + hi) / 2.0)

        tid = f"GRD_{uuid.uuid4().hex[:8].upper()}"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="GRID",
            symbol=sym,
            name=meta.name,
            side=Side.BUY,
            status="ACTIVE",
            grid_lower=lo,
            grid_upper=hi,
            grid_step=step,
            grid_anchor_price=anchor,
            shares_per_grid=req.shares_per_grid,
            order_type=req.order_type,
            total_quantity=req.shares_per_grid * req.max_total_trades,
            slices_total=req.max_total_trades,
            slices_done=0,
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"量化网格 [¥{lo:.2f}~¥{hi:.2f}] {req.grid_levels}档 · 步长 ¥{step:.2f} / 每格 {req.shares_per_grid // 100}手",
            last_message=f"网格运行中 · 锚定价 ¥{anchor:.2f} (下吸 ≤¥{anchor - step:.2f} / 上抛 ≥¥{anchor + step:.2f})",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_pairs_algo(self, req: CreatePairsAlgoRequest) -> AlgoTaskRecord:
        """创建统计套利配对价差自动触发算法（监控双标的比价 price_a / price_b，触线自动先卖后买双腿执行）。"""
        sym_a = normalize_symbol(req.symbol_a)
        sym_b = normalize_symbol(req.symbol_b)
        if sym_a == sym_b:
            raise ValueError("配对交易的两个标的不能相同")
        meta_a = await self.ensure_symbol(sym_a)
        meta_b = await self.ensure_symbol(sym_b)
        if req.qty_a <= 0 and req.qty_b <= 0:
            raise ValueError("至少一腿下单股数必须大于 0")
        if req.qty_a > 0 and req.action_on_trigger in ("BUY_A_SELL_B", "BUY_A_ONLY"):
            ok_a, err_a = validate_buy_quantity(meta_a.board, req.qty_a)
            if not ok_a:
                raise ValueError(f"标的 A 买入数量无效：{err_a}")
        if req.qty_a > 0 and req.action_on_trigger == "SELL_A_BUY_B":
            pos_a = self.account.positions.get(sym_a)
            avail_a = pos_a.available_qty(self.account.t_plus_1_enabled) if pos_a else 0
            ok_sa, err_sa = (
                validate_sell_quantity(meta_a.board, req.qty_a, avail_a)
                if avail_a > 0
                else validate_buy_quantity(meta_a.board, req.qty_a)
            )
            if not ok_sa:
                raise ValueError(f"标的 A 卖出数量无效：{err_sa}")
        if req.qty_b > 0 and req.action_on_trigger in ("SELL_A_BUY_B", "BUY_B_ONLY"):
            ok_b, err_b = validate_buy_quantity(meta_b.board, req.qty_b)
            if not ok_b:
                raise ValueError(f"标的 B 买入数量无效：{err_b}")
        if req.qty_b > 0 and req.action_on_trigger == "BUY_A_SELL_B":
            pos_b = self.account.positions.get(sym_b)
            avail_b = pos_b.available_qty(self.account.t_plus_1_enabled) if pos_b else 0
            ok_sb, err_sb = (
                validate_sell_quantity(meta_b.board, req.qty_b, avail_b)
                if avail_b > 0
                else validate_buy_quantity(meta_b.board, req.qty_b)
            )
            if not ok_sb:
                raise ValueError(f"标的 B 卖出数量无效：{err_sb}")

        tid = f"PRS_{uuid.uuid4().hex[:8].upper()}"
        op_s = "≤" if req.trigger_ratio_op == "LTE" else "≥"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="PAIRS_TRIGGER",
            symbol=sym_a,
            name=f"{meta_a.name}/{meta_b.name}",
            side=Side.BUY if "BUY_A" in req.action_on_trigger else Side.SELL,
            status="ACTIVE",
            trigger_op=req.trigger_ratio_op,
            trigger_price=round(float(req.trigger_ratio), 6),
            pair_symbol_b=sym_b,
            pair_action=req.action_on_trigger,
            pair_qty_a=req.qty_a,
            pair_qty_b=req.qty_b,
            order_type=req.order_type,
            total_quantity=req.qty_a + req.qty_b,
            slices_total=2 if (req.qty_a > 0 and req.qty_b > 0) else 1,
            slices_done=0,
            created_at=time.time(),
            time_str=self._current_time_str(sym_a),
            source=req.source,
            note=req.note or f"配对价差触发：{sym_a}/{sym_b} {op_s} {req.trigger_ratio:.4f} 执行 {req.action_on_trigger}",
            last_message=f"配对监控中：等待 {sym_a}/{sym_b} {op_s} {req.trigger_ratio:.4f}",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_board_sniper_order(self, req: CreateBoardSniperRequest) -> AlgoTaskRecord:
        """创建 A 股打板扫板 / 炸板二次回封狙击算法 (BOARD_SNIPER)。"""
        meta = await self.ensure_symbol(req.symbol)
        sym = meta.symbol
        ok_q, err_q = validate_buy_quantity(meta.board, req.quantity)
        if not ok_q:
            raise ValueError(err_q)
        tid = f"BRD_{uuid.uuid4().hex[:8].upper()}"
        mode_cn = "涨停扫板狙击" if req.mode == "SWEEP_BOARD" else "炸板回封打板"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="BOARD_SNIPER",
            symbol=sym,
            name=meta.name,
            side=Side.BUY,
            status="ACTIVE",
            board_sniper_mode=req.mode,
            board_trigger_pct=float(req.trigger_pct_of_limit),
            board_max_ask_lots=int(req.max_ask_lots_to_fire),
            board_min_attention=float(req.min_attention_score),
            board_weak_seal_pct=req.cancel_if_weak_seal_pct,
            order_type=OrderType.LIMIT,
            limit_price=meta.limit_up,
            total_quantity=req.quantity,
            slices_total=1,
            slices_done=0,
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"{mode_cn}：触及涨停 {req.trigger_pct_of_limit:.1f}% 且卖一≤{req.max_ask_lots_to_fire}手按涨停价点火 {req.quantity // 100}手",
            last_message=f"{mode_cn}监控中（目标价带 ≥{req.trigger_pct_of_limit:.1f}% 涨停价）",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def create_vwap_order(self, req: CreateVwapRequest) -> AlgoTaskRecord:
        """创建机构级 VWAP 成交量剖面拆单（默认按 A 股真实 U 型开/尾盘放量权重分配各片手数）。"""
        sym = normalize_symbol(req.symbol)
        if sym not in self.metas:
            await self.ensure_symbol(sym)
        meta = self.metas[sym]
        if req.side == Side.BUY:
            ok_q, err_q = validate_buy_quantity(meta.board, req.total_quantity)
            if not ok_q:
                raise ValueError(err_q)

        min_slice = 200 if meta.board == "STAR" else 100
        n = min(int(req.slices), max(1, req.total_quantity // min_slice))
        raw_w: list[float] = []
        for i in range(n):
            u = i / max(1, n - 1)  # 0.0 -> 1.0
            if req.profile == "ASHARE_U":
                # Classic A-share U-curve: heavy opening/closing volume, lighter mid-session
                w = 0.65 + 1.55 * ((2.0 * u - 1.0) ** 2)
            elif req.profile == "FRONT_LOADED":
                w = 1.8 - 1.2 * u
            else:  # BACK_LOADED
                w = 0.6 + 1.2 * u
            raw_w.append(max(0.15, w))
        tot_w = sum(raw_w)
        weights = [round(w / tot_w, 4) for w in raw_w]
        q_lbl = self._fmt_algo_qty(req.total_quantity, meta.board)

        tid = f"VWP_{uuid.uuid4().hex[:8].upper()}"
        rec = AlgoTaskRecord(
            task_id=tid,
            kind="VWAP",
            symbol=sym,
            name=meta.name,
            side=req.side,
            status="ACTIVE",
            vwap_profile=req.profile,
            vwap_weights=weights,
            order_type=req.order_type,
            limit_price=round_price(req.limit_price) if req.limit_price else None,
            total_quantity=req.total_quantity,
            slices_total=n,
            slices_done=0,
            interval_sec=req.interval_sec,
            next_run_at=time.time(),
            created_at=time.time(),
            time_str=self._current_time_str(sym),
            source=req.source,
            note=req.note or f"VWAP({req.profile}) 拆 {n} 片 · 共 {q_lbl} / 间隔 {req.interval_sec:.1f}s",
            last_message=f"VWAP 剖面已启动（0/{n}片 · 权重首片 {weights[0]*100:.1f}% / 尾片 {weights[-1]*100:.1f}%）",
        )
        self.algo_tasks[tid] = rec
        self.algo_sequence.insert(0, tid)
        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return rec

    async def cancel_algo_task(self, task_id: str) -> AlgoTaskRecord:
        t = self.algo_tasks.get(task_id)
        if not t:
            raise KeyError(f"未找到条件单/TWAP任务: {task_id}")
        if t.status == "ACTIVE":
            t.status = "CANCELLED"
            t.last_message = f"已手动撤销（已执行 {t.executed_quantity // 100}/{t.total_quantity // 100}手）"
            self._save_algo_tasks()
            await self._broadcast_state_frame(include_account=True)
        return t

    async def modify_algo_task(self, task_id: str, req: ModifyAlgoTaskRequest) -> AlgoTaskRecord:
        """Modify trigger price on an ACTIVE CONDITIONAL / OCO / TRAILING_STOP task with OCO invariant checks."""
        t = self.algo_tasks.get(task_id)
        if not t:
            raise KeyError(f"未找到条件单/算法任务: {task_id}")
        if t.status != "ACTIVE":
            raise ValueError(f"任务 {task_id} 当前状态为 {t.status}，无法修改触发价")
        if t.kind not in ("CONDITIONAL", "TRAILING_STOP"):
            raise ValueError(f"任务类型 {t.kind} 不支持拖拽修改触发价")

        new_px = round_price(float(req.trigger_price))
        if new_px <= 0:
            raise ValueError("触发价必须大于 0")

        # Enforce OCO invariant: take-profit leg (GTE) MUST stay strictly above stop-loss leg (LTE)
        if t.oco_group_id:
            for other_id, other in self.algo_tasks.items():
                if other_id != t.task_id and other.oco_group_id == t.oco_group_id and other.status == "ACTIVE" and other.trigger_price is not None:
                    if t.trigger_op == "GTE" and other.trigger_op == "LTE" and new_px <= float(other.trigger_price):
                        raise ValueError(f"OCO 止盈价 ¥{new_px:.2f} 必须严格高于止损价 ¥{float(other.trigger_price):.2f}")
                    if t.trigger_op == "LTE" and other.trigger_op == "GTE" and new_px >= float(other.trigger_price):
                        raise ValueError(f"OCO 止损价 ¥{new_px:.2f} 必须严格低于止盈价 ¥{float(other.trigger_price):.2f}")

        old_px = float(t.trigger_price or 0.0)
        t.trigger_price = new_px
        op_sym = "≥" if t.trigger_op == "GTE" else "≤"
        if t.oco_group_id:
            leg_cn = "OCO止盈" if t.trigger_op == "GTE" else "OCO止损"
            t.last_message = f"{leg_cn}监听中（{op_sym} ¥{new_px:.2f}，原 ¥{old_px:.2f} 图表调价）"
        elif t.kind == "TRAILING_STOP":
            t.last_message = f"移动止损已调价至 ≤ ¥{new_px:.2f}（原 ¥{old_px:.2f}）"
        else:
            t.last_message = f"条件单监听中（{op_sym} ¥{new_px:.2f}，原 ¥{old_px:.2f} 图表调价）"

        self._save_algo_tasks()
        await self._broadcast_state_frame(include_account=True)
        return t

    async def evaluate_algo_tasks(self, force_twap: bool = False) -> bool:
        """Evaluate all ACTIVE conditional triggers & TWAP slices against live orderbooks."""
        changed = False
        now = time.time()
        for tid in list(self.algo_sequence):
            t = self.algo_tasks.get(tid)
            if not t or t.status != "ACTIVE":
                continue
            snap = self.get_orderbook(t.symbol)
            if self.mode == MarketMode.SIM and (snap.session_phase == SessionPhase.CLOSED or is_call_auction_phase(snap.session_phase)):
                continue
            t_meta = self.metas.get(t.symbol)
            t_board = t_meta.board if t_meta else ("STAR" if t.symbol.startswith(("sh688", "sh689")) else "MAIN")
            min_slice = 200 if t_board == "STAR" else 100

            if t.kind == "CONDITIONAL" and t.trigger_price is not None:
                hit = (
                    (t.trigger_op == "GTE" and snap.last_price >= t.trigger_price)
                    or (t.trigger_op == "LTE" and snap.last_price <= t.trigger_price)
                )
                if not hit:
                    continue
                child = await self.place_order(
                    PlaceOrderRequest(
                        symbol=t.symbol,
                        side=t.side,
                        order_type=t.order_type,
                        price=t.limit_price,
                        quantity=t.total_quantity,
                        source=t.source if t.source != "HUMAN" else f"ALGO:{t.task_id}",
                        reason=f"条件单触发(现价¥{snap.last_price:.2f} {t.trigger_op} ¥{t.trigger_price:.2f})",
                    )
                )
                t.child_order_ids.append(child.order_id)
                t.slices_done = 1
                t.executed_quantity += child.filled_quantity
                if child.status == OrderStatus.REJECTED:
                    t.status = "FAILED"
                    t.last_message = f"已触发但子单被拒：{child.reject_reason}"
                else:
                    t.status = "COMPLETED"
                    t.last_message = f"已触发 @ ¥{snap.last_price:.2f} -> 成交 {self._fmt_algo_qty(child.filled_quantity, t_board)} ({child.status.value})"
                # Auto-cancel sibling leg if this task belongs to an OCO bracket group!
                if t.oco_group_id:
                    for other_id, other in self.algo_tasks.items():
                        if other_id != t.task_id and other.oco_group_id == t.oco_group_id and other.status == "ACTIVE":
                            other.status = "CANCELLED"
                            other.last_message = f"OCO 另一侧 ({t.task_id}) 已触发，自动联动撤销"
                changed = True

            elif t.kind == "TWAP":
                if not force_twap and now < t.next_run_at:
                    continue
                rem_slices = max(1, t.slices_total - t.slices_done)
                rem_qty = max(0, t.total_quantity - t.executed_quantity)
                if rem_qty <= 0 or (rem_qty < min_slice and t.side == Side.BUY):
                    t.status = "COMPLETED"
                    t.last_message = f"TWAP 完成：累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}"
                    changed = True
                    continue
                if rem_qty < min_slice and t.side == Side.SELL:
                    slice_qty = rem_qty  # Odd-lot full clearance on SELL
                elif rem_slices == 1:
                    slice_qty = rem_qty
                else:
                    raw_slice = (rem_qty // rem_slices // 100) * 100
                    slice_qty = max(min_slice, min(rem_qty, raw_slice))
                    # Avoid leaving an un-buyable < min_slice remainder stub on BUY (especially STAR < 200!)
                    if t.side == Side.BUY and 0 < (rem_qty - slice_qty) < min_slice:
                        slice_qty = rem_qty

                child = await self.place_order(
                    PlaceOrderRequest(
                        symbol=t.symbol,
                        side=t.side,
                        order_type=t.order_type,
                        price=t.limit_price,
                        quantity=slice_qty,
                        source=t.source if t.source != "HUMAN" else f"TWAP:{t.task_id}",
                        reason=f"TWAP 第{t.slices_done + 1}/{t.slices_total}片 ({self._fmt_algo_qty(slice_qty, t_board)})",
                    )
                )
                t.child_order_ids.append(child.order_id)
                t.slices_done += 1
                t.executed_quantity += child.filled_quantity
                t.next_run_at = now + t.interval_sec
                if t.slices_done >= t.slices_total or t.executed_quantity >= t.total_quantity:
                    t.status = "COMPLETED"
                    t.last_message = f"TWAP 全部完成（{t.slices_done}/{t.slices_total}片 · 累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}）"
                elif child.status == OrderStatus.REJECTED:
                    t.last_message = f"第{t.slices_done}/{t.slices_total}片被拒：{child.reject_reason}"
                else:
                    t.last_message = f"第{t.slices_done}/{t.slices_total}片成 {self._fmt_algo_qty(child.filled_quantity, t_board)} · 累计 {self._fmt_algo_qty(t.executed_quantity, t_board)}/{self._fmt_algo_qty(t.total_quantity, t_board)}"
                changed = True

            elif t.kind == "POV":
                rem_qty = max(0, t.total_quantity - t.executed_quantity)
                if rem_qty <= 0 or (rem_qty < min_slice and t.side == Side.BUY):
                    t.status = "COMPLETED"
                    t.last_message = f"POV 完成：累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}"
                    changed = True
                    continue
                cur_vol_shares = max(0, snap.total_volume_lots * 100)
                delta_shares = max(0, cur_vol_shares - t.last_market_vol_shares)
                rate = max(0.02, min(0.50, (t.participation_rate_pct or 15.0) / 100.0))
                eff_max_slice = max(min_slice, t.max_slice_lots * 100)
                if rem_qty < min_slice and t.side == Side.SELL:
                    slice_qty = rem_qty
                else:
                    raw_slice = (int(delta_shares * rate) // 100) * 100
                    if force_twap and raw_slice < min_slice:
                        raw_slice = min(rem_qty, max(min_slice, min(eff_max_slice, (rem_qty // 2 // 100) * 100 or min_slice)))
                    if raw_slice < min_slice:
                        continue
                    slice_qty = min(rem_qty, eff_max_slice, raw_slice)
                    slice_qty = max(min_slice, (slice_qty // 100) * 100) if slice_qty >= min_slice else 0
                    if slice_qty < min_slice:
                        continue
                    if t.side == Side.BUY and 0 < (rem_qty - slice_qty) < min_slice:
                        slice_qty = rem_qty
                t.last_market_vol_shares = cur_vol_shares
                child = await self.place_order(
                    PlaceOrderRequest(
                        symbol=t.symbol,
                        side=t.side,
                        order_type=t.order_type,
                        price=t.limit_price,
                        quantity=slice_qty,
                        source=t.source if t.source != "HUMAN" else f"POV:{t.task_id}",
                        reason=f"POV({(t.participation_rate_pct or 15):.0f}%) 跟量第{t.slices_done + 1}笔 ({self._fmt_algo_qty(slice_qty, t_board)})",
                    )
                )
                t.child_order_ids.append(child.order_id)
                t.slices_done += 1
                t.executed_quantity += child.filled_quantity
                # Refresh volume baseline after our own fill so we don't chase our own print!
                t.last_market_vol_shares = max(t.last_market_vol_shares, self.get_orderbook(t.symbol).total_volume_lots * 100)
                if t.executed_quantity >= t.total_quantity:
                    t.status = "COMPLETED"
                    t.last_message = f"POV 全部完成（共{t.slices_done}笔 · 累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}）"
                elif child.status == OrderStatus.REJECTED:
                    t.last_message = f"POV 第{t.slices_done}笔被拒：{child.reject_reason}"
                else:
                    t.last_message = f"POV 第{t.slices_done}笔成 {self._fmt_algo_qty(child.filled_quantity, t_board)} · 累计 {self._fmt_algo_qty(t.executed_quantity, t_board)}/{self._fmt_algo_qty(t.total_quantity, t_board)}"
                changed = True

            elif t.kind == "TRAILING_STOP":
                lp = snap.last_price
                if lp <= 0 or not t.trail_pct:
                    continue
                if not t.activated and t.activation_price is not None:
                    if (t.side == Side.SELL and lp >= t.activation_price) or (t.side == Side.BUY and lp <= t.activation_price):
                        t.activated = True
                        t.extreme_price = lp
                    else:
                        continue
                # Update high/low watermark dynamically
                if t.side == Side.SELL:
                    prev_ext = t.extreme_price if (t.extreme_price and t.extreme_price > 0) else lp
                    if lp > prev_ext:
                        t.extreme_price = lp
                    dyn_trig = round_price((t.extreme_price or lp) * (1.0 - t.trail_pct / 100.0))
                    t.trigger_price = dyn_trig
                    t.last_message = f"移动止损追踪中 · 峰值 ¥{(t.extreme_price or lp):.2f} → 触发价 ¥{dyn_trig:.2f}"
                    hit = lp <= dyn_trig
                else:
                    prev_ext = t.extreme_price if (t.extreme_price and t.extreme_price > 0) else lp
                    if lp < prev_ext:
                        t.extreme_price = lp
                    dyn_trig = round_price((t.extreme_price or lp) * (1.0 + t.trail_pct / 100.0))
                    t.trigger_price = dyn_trig
                    t.last_message = f"移动追买追踪中 · 谷值 ¥{(t.extreme_price or lp):.2f} → 触发价 ¥{dyn_trig:.2f}"
                    hit = lp >= dyn_trig
                if not hit:
                    continue
                child = await self.place_order(
                    PlaceOrderRequest(
                        symbol=t.symbol,
                        side=t.side,
                        order_type=t.order_type,
                        quantity=t.total_quantity,
                        source=t.source if t.source != "HUMAN" else f"TRAIL:{t.task_id}",
                        reason=f"移动追踪触发(极值¥{(t.extreme_price or lp):.2f} 回撤{t.trail_pct:.2f}% 现价¥{lp:.2f})",
                    )
                )
                t.child_order_ids.append(child.order_id)
                t.slices_done = 1
                t.executed_quantity += child.filled_quantity
                if child.status == OrderStatus.REJECTED:
                    t.status = "FAILED"
                    t.last_message = f"移动追踪已触发但被拒：{child.reject_reason}"
                else:
                    t.status = "COMPLETED"
                    t.last_message = f"移动追踪已触发 @ ¥{lp:.2f} -> 成交 {child.filled_quantity // 100}手"
                changed = True

            elif t.kind == "VWAP":
                if not force_twap and now < t.next_run_at:
                    continue
                rem_slices = max(1, t.slices_total - t.slices_done)
                rem_qty = max(0, t.total_quantity - t.executed_quantity)
                if rem_qty <= 0 or (rem_qty < min_slice and t.side == Side.BUY):
                    t.status = "COMPLETED"
                    t.last_message = f"VWAP 完成：累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}"
                    changed = True
                    continue
                if rem_qty < min_slice and t.side == Side.SELL:
                    slice_qty = rem_qty
                elif rem_slices == 1:
                    slice_qty = rem_qty
                else:
                    w = t.vwap_weights[t.slices_done] if t.slices_done < len(t.vwap_weights) else (1.0 / max(1, t.slices_total))
                    raw_s = (int(round(t.total_quantity * w)) // 100) * 100
                    slice_qty = max(min_slice, min(rem_qty, raw_s))
                    if t.side == Side.BUY and 0 < (rem_qty - slice_qty) < min_slice:
                        slice_qty = rem_qty
                child = await self.place_order(
                    PlaceOrderRequest(
                        symbol=t.symbol,
                        side=t.side,
                        order_type=t.order_type,
                        price=t.limit_price,
                        quantity=slice_qty,
                        source=t.source if t.source != "HUMAN" else f"VWAP:{t.task_id}",
                        reason=f"VWAP({t.vwap_profile or 'ASHARE_U'}) 第{t.slices_done + 1}/{t.slices_total}片 ({self._fmt_algo_qty(slice_qty, t_board)})",
                    )
                )
                t.child_order_ids.append(child.order_id)
                t.slices_done += 1
                t.executed_quantity += child.filled_quantity
                t.next_run_at = now + t.interval_sec
                if t.slices_done >= t.slices_total or t.executed_quantity >= t.total_quantity:
                    t.status = "COMPLETED"
                    t.last_message = f"VWAP 全部完成（{t.slices_done}/{t.slices_total}片 · 累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}）"
                elif child.status == OrderStatus.REJECTED:
                    t.last_message = f"VWAP 第{t.slices_done}/{t.slices_total}片被拒：{child.reject_reason}"
                else:
                    t.last_message = f"VWAP 第{t.slices_done}/{t.slices_total}片成 {self._fmt_algo_qty(child.filled_quantity, t_board)} · 累计 {self._fmt_algo_qty(t.executed_quantity, t_board)}/{self._fmt_algo_qty(t.total_quantity, t_board)}"
                changed = True

            elif t.kind == "SNIPER":
                rem_qty = max(0, t.total_quantity - t.executed_quantity)
                if rem_qty <= 0 or (rem_qty < min_slice and t.side == Side.BUY):
                    t.status = "COMPLETED"
                    t.last_message = f"SNIPER 狙击完成：累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}"
                    changed = True
                    continue
                if t.expires_at and now >= t.expires_at:
                    t.status = "COMPLETED" if t.executed_quantity > 0 else "CANCELLED"
                    t.last_message = f"SNIPER 超时自动收队：累计成交 {self._fmt_algo_qty(t.executed_quantity, t_board)}/{self._fmt_algo_qty(t.total_quantity, t_board)}"
                    changed = True
                    continue
                lim_p = t.limit_price or snap.last_price
                if t.side == Side.BUY:
                    avail_shares = sum(l.volume for l in snap.asks if l.price <= lim_p + 1e-6)
                else:
                    avail_shares = sum(l.volume for l in snap.bids if l.price >= lim_p - 1e-6)
                avail_lots = avail_shares // 100
                if avail_lots < max(1, t.min_sweep_lots):
                    continue
                eff_max_slice = max(min_slice, t.max_slice_lots * 100)
                if rem_qty < min_slice and t.side == Side.SELL:
                    shoot_shares = rem_qty
                else:
                    shoot_shares = min(rem_qty, eff_max_slice, avail_lots * 100)
                    if shoot_shares < min_slice:
                        continue
                    if t.side == Side.BUY and 0 < (rem_qty - shoot_shares) < min_slice:
                        shoot_shares = rem_qty
                child = await self.place_order(
                    PlaceOrderRequest(
                        symbol=t.symbol,
                        side=t.side,
                        order_type=OrderType.LIMIT_IOC,
                        price=lim_p,
                        quantity=shoot_shares,
                        source=t.source if t.source != "HUMAN" else f"SNIPER:{t.task_id}",
                        reason=f"SNIPER隐身狙击 @ ¥{lim_p:.2f} (对手盘达标 {avail_lots}手，狙击 {self._fmt_algo_qty(shoot_shares, t_board)})",
                    )
                )
                t.child_order_ids.append(child.order_id)
                t.slices_done += 1
                t.executed_quantity += child.filled_quantity
                if t.executed_quantity >= t.total_quantity:
                    t.status = "COMPLETED"
                    t.last_message = f"SNIPER 全部狙击完成（{t.slices_done}次 · 共 {self._fmt_algo_qty(t.executed_quantity, t_board)}）"
                elif child.status == OrderStatus.REJECTED:
                    t.last_message = f"SNIPER 第{t.slices_done}次被拒：{child.reject_reason}"
                else:
                    t.last_message = f"SNIPER 狙击命中 {self._fmt_algo_qty(child.filled_quantity, t_board)} · 累计 {self._fmt_algo_qty(t.executed_quantity, t_board)}/{self._fmt_algo_qty(t.total_quantity, t_board)}"
                changed = True

            elif t.kind == "GRID":
                lp = snap.last_price
                if lp <= 0 or not t.grid_step or t.grid_lower is None or t.grid_upper is None or t.grid_anchor_price is None:
                    continue
                if t.slices_done >= t.slices_total:
                    t.status = "COMPLETED"
                    t.last_message = f"网格已达最大触发次数 ({t.slices_done}/{t.slices_total})，自动停止"
                    changed = True
                    continue
                step = t.grid_step
                anchor = t.grid_anchor_price
                qty_g = max(min_slice, t.shares_per_grid)

                if lp <= anchor - step + 1e-6 and lp >= t.grid_lower - 1e-6:
                    child = await self.place_order(
                        PlaceOrderRequest(
                            symbol=t.symbol,
                            side=Side.BUY,
                            order_type=t.order_type,
                            quantity=qty_g,
                            source=t.source if t.source != "HUMAN" else f"GRID:{t.task_id}",
                            reason=f"网格下穿低吸 (现价¥{lp:.2f} ≤ 买格¥{anchor - step:.2f})",
                        )
                    )
                    t.child_order_ids.append(child.order_id)
                    if child.filled_quantity > 0:
                        t.slices_done += 1
                        t.executed_quantity += child.filled_quantity
                        t.grid_anchor_price = round_price(max(t.grid_lower, anchor - step))
                        t.last_message = f"网格低吸成交 {child.filled_quantity // 100}手 @ ¥{child.avg_fill_price:.2f} · 新锚点 ¥{t.grid_anchor_price:.2f}"
                    else:
                        t.last_message = f"网格低吸未成：{child.reject_reason or child.status.value}"
                    if t.slices_done >= t.slices_total:
                        t.status = "COMPLETED"
                    changed = True
                elif lp >= anchor + step - 1e-6 and lp <= t.grid_upper + 1e-6:
                    pos = self.account.positions.get(t.symbol)
                    avail = pos.available_qty(self.account.t_plus_1_enabled) if pos else 0
                    if avail < qty_g:
                        t.last_message = f"触及上抛格 ¥{anchor + step:.2f} 但可卖仅 {avail}股（受 T+1/持仓约束），等待解锁"
                        changed = True
                        continue
                    child = await self.place_order(
                        PlaceOrderRequest(
                            symbol=t.symbol,
                            side=Side.SELL,
                            order_type=t.order_type,
                            quantity=qty_g,
                            source=t.source if t.source != "HUMAN" else f"GRID:{t.task_id}",
                            reason=f"网格上穿高抛 (现价¥{lp:.2f} ≥ 卖格¥{anchor + step:.2f})",
                        )
                    )
                    t.child_order_ids.append(child.order_id)
                    if child.filled_quantity > 0:
                        t.slices_done += 1
                        t.executed_quantity += child.filled_quantity
                        t.grid_anchor_price = round_price(min(t.grid_upper, anchor + step))
                        t.last_message = f"网格高抛成交 {child.filled_quantity // 100}手 @ ¥{child.avg_fill_price:.2f} · 新锚点 ¥{t.grid_anchor_price:.2f}"
                    else:
                        t.last_message = f"网格高抛未成：{child.reject_reason or child.status.value}"
                    if t.slices_done >= t.slices_total:
                        t.status = "COMPLETED"
                    changed = True

            elif t.kind == "PAIRS_TRIGGER":
                sym_b = t.pair_symbol_b
                if not sym_b or sym_b not in self.metas or t.trigger_price is None:
                    continue
                pa = snap.last_price
                pb = self.get_orderbook(sym_b).last_price
                if pa <= 0 or pb <= 0:
                    continue
                ratio = pa / pb
                hit = (t.trigger_op == "LTE" and ratio <= t.trigger_price) or (
                    t.trigger_op == "GTE" and ratio >= t.trigger_price
                )
                if not hit:
                    continue
                # Build legs strictly SELL first then BUY (frees cash!)
                act = t.pair_action or "BUY_A_SELL_B"
                legs_to_run: list[tuple[str, Side, int]] = []
                if act == "BUY_A_SELL_B":
                    if t.pair_qty_b > 0:
                        legs_to_run.append((sym_b, Side.SELL, t.pair_qty_b))
                    if t.pair_qty_a > 0:
                        legs_to_run.append((t.symbol, Side.BUY, t.pair_qty_a))
                elif act == "SELL_A_BUY_B":
                    if t.pair_qty_a > 0:
                        legs_to_run.append((t.symbol, Side.SELL, t.pair_qty_a))
                    if t.pair_qty_b > 0:
                        legs_to_run.append((sym_b, Side.BUY, t.pair_qty_b))
                elif act == "BUY_A_ONLY" and t.pair_qty_a > 0:
                    legs_to_run.append((t.symbol, Side.BUY, t.pair_qty_a))
                elif act == "BUY_B_ONLY" and t.pair_qty_b > 0:
                    legs_to_run.append((sym_b, Side.BUY, t.pair_qty_b))

                filled_legs = 0
                for leg_sym, leg_side, leg_qty in legs_to_run:
                    child = await self.place_order(
                        PlaceOrderRequest(
                            symbol=leg_sym,
                            side=leg_side,
                            order_type=t.order_type,
                            quantity=leg_qty,
                            source=t.source if t.source != "HUMAN" else f"PAIRS:{t.task_id}",
                            reason=f"配对触发({t.symbol}/{sym_b}={ratio:.4f}) {act}",
                        )
                    )
                    t.child_order_ids.append(child.order_id)
                    t.slices_done += 1
                    t.executed_quantity += child.filled_quantity
                    if child.filled_quantity > 0:
                        filled_legs += 1

                t.status = "COMPLETED" if filled_legs > 0 else "FAILED"
                has_star_pair = (
                    (self.metas.get(t.symbol) and self.metas[t.symbol].board == "STAR")
                    or (self.metas.get(sym_b) and self.metas[sym_b].board == "STAR")
                    or (t.executed_quantity % 100 != 0)
                )
                qty_lbl = f"{t.executed_quantity}股" if has_star_pair else f"{t.executed_quantity // 100}手"
                t.last_message = f"配对价差 {ratio:.4f} 触发 {act}：成功执行 {filled_legs}/{len(legs_to_run)} 腿（共 {qty_lbl}）"
                self.hub.emit(
                    "PAIRS_ALGO_TRIGGERED",
                    t.last_message,
                    symbol=t.symbol,
                    source=t.source,
                    payload={"task_id": t.task_id, "symbol_a": t.symbol, "symbol_b": sym_b, "ratio": round(ratio, 4), "action": act},
                )
                changed = True

            elif t.kind == "BOARD_SNIPER":
                lu_px = snap.limit_up
                if lu_px <= 0:
                    continue
                if snap.board_state == "BIG_NOODLE_DUMP":
                    t.last_message = "监测到炸板大面跳水状态，安全回避暂不打板！"
                    continue
                if snap.attention_score < t.board_min_attention:
                    continue
                trigger_px = round_price(lu_px * (t.board_trigger_pct / 100.0))
                ask1_lots = snap.asks[0].lots if snap.asks else 0
                mode = t.board_sniper_mode or "SWEEP_BOARD"

                should_fire = False
                if mode == "SWEEP_BOARD":
                    if (not snap.is_limit_up) and snap.last_price >= trigger_px and ask1_lots <= t.board_max_ask_lots:
                        should_fire = True
                elif mode == "RESEAL_SNIPER":
                    if (
                        snap.broken_board_count >= 1
                        and snap.board_state == "BROKEN_BATTLE"
                        and snap.last_price >= trigger_px
                        and snap.retail_fomo_sentiment > 0.0
                        and ask1_lots <= t.board_max_ask_lots
                    ):
                        should_fire = True

                if should_fire:
                    child = await self.place_order(
                        PlaceOrderRequest(
                            symbol=t.symbol,
                            side=Side.BUY,
                            order_type=OrderType.LIMIT,
                            price=lu_px,
                            quantity=t.total_quantity,
                            source=t.source if t.source != "HUMAN" else f"BOARD:{t.task_id}",
                            reason=f"打板机({mode}) 现价¥{snap.last_price:.2f} 卖一{ask1_lots}手 按涨停价¥{lu_px:.2f}扫板点火",
                        )
                    )
                    t.child_order_ids.append(child.order_id)
                    t.slices_done = 1
                    t.executed_quantity = child.filled_quantity
                    t.status = "COMPLETED" if child.status != OrderStatus.REJECTED else "FAILED"
                    t.last_message = (
                        f"🔥 打板机({mode})已点火：按涨停价 ¥{lu_px:.2f} 报单 {t.total_quantity // 100}手"
                        f"（即时成 {child.filled_quantity // 100}手，状态 {child.status.value}）"
                    )
                    self.hub.emit(
                        "BOARD_SNIPER_FIRED",
                        t.last_message,
                        symbol=t.symbol,
                        source=t.source,
                        payload={"task_id": t.task_id, "mode": mode, "limit_up": lu_px, "filled_qty": child.filled_quantity, "status": child.status.value},
                    )
                    changed = True
        if changed:
            self._save_algo_tasks()
        return changed

    # ---------- Controls ----------

    async def apply_control(self, req: SimControlRequest) -> dict[str, Any]:
        target_sym = normalize_symbol(req.symbol) if req.symbol else self.active_symbol
        if target_sym not in self.metas:
            target_sym = self.active_symbol

        if req.mode is not None and req.mode != self.mode:
            await self.cancel_all_open_orders(force=True)
            self.mode = req.mode

        if req.clone_live_to_sim:
            live = self.live_engines[target_sym]
            try:
                fresh_q = (await self.feed.fetch_quotes_batch([target_sym])).get(target_sym)
                if fresh_q is not None:
                    live.on_quote(fresh_q)
            except Exception:
                pass
            if live.last_quote:
                live_snap = live.snapshot()
                sim_t = self.sim_engines[target_sym]
                # Reset profile to NORMAL before exact 1-to-1 live book clone so 5-level lots match exchange identically!
                sim_t.liquidity_profile = LiquidityProfile.NORMAL
                sim_t.seed_from_live_data(
                    last_price=live.last_quote.last_price,
                    prev_close=live.last_quote.prev_close,
                    open_price=live.last_quote.open_price,
                    high_price=live.last_quote.high_price,
                    low_price=live.last_quote.low_price,
                    asks=live_snap.asks,
                    bids=live_snap.bids,
                    intraday=live.intraday or None,
                    klines_1d=live.klines_1d or None,
                    klines_5m=live.klines_5m or None,
                    klines_15m=live.klines_15m or None,
                    total_vol_shares=live.last_quote.total_volume_shares,
                    total_turnover=live.last_quote.total_turnover,
                    outer_lots=live.last_quote.outer_lots,
                    inner_lots=live.last_quote.inner_lots,
                    pe_ttm=live.last_quote.pe_ttm,
                    pb=live.last_quote.pb,
                    market_cap_yi=live.last_quote.market_cap_yi,
                    float_cap_yi=live.last_quote.float_cap_yi,
                    limit_up=live.last_quote.limit_up,
                    limit_down=live.last_quote.limit_down,
                    volume_ratio=live.last_quote.volume_ratio,
                )
            if self.mode == MarketMode.LIVE:
                await self.cancel_all_open_orders(force=True)
                self.mode = MarketMode.SIM

        if req.paused is not None:
            self.paused = req.paused
        if req.speed is not None:
            self.speed = req.speed
        if req.allow_live_after_hours is not None:
            self.allow_live_after_hours = req.allow_live_after_hours
        if req.t_plus_1_enabled is not None:
            self.account.t_plus_1_enabled = req.t_plus_1_enabled
        if req.price_cage_enabled is not None:
            self.price_cage_enabled = req.price_cage_enabled
        if req.risk_enabled is not None:
            self.risk_enabled = req.risk_enabled
        if req.max_single_position_pct is not None:
            self.max_single_position_pct = float(req.max_single_position_pct)
        if req.max_daily_loss_pct is not None:
            self.max_daily_loss_pct = float(req.max_daily_loss_pct)
        if req.latency_ms is not None:
            self.latency_ms = req.latency_ms
        if req.default_stp_mode is not None:
            self.default_stp_mode = req.default_stp_mode
        if req.liquidity_profile is not None:
            self.sim_engines[target_sym].set_liquidity_profile(req.liquidity_profile)
        if req.scenario is not None:
            self.sim_engines[target_sym].trigger_scenario(req.scenario)
        if req.jump_session is not None:
            await self.cancel_all_open_orders(symbol=target_sym, force=True)
            self.sim_engines[target_sym].jump_session(req.jump_session)

        if req.step_ticks is not None and req.step_ticks > 0:
            sim = self.sim_engines[target_sym]
            for _ in range(req.step_ticks):
                self.sim_ticks_processed += 1
                passive_fills = sim.step(dt_sec=0.5)
                if passive_fills:
                    self._settle_passive_fills(target_sym, passive_fills)
                if self.recorder.active and (not self.recorder.active_symbols or target_sym in self.recorder.active_symbols):
                    self.recorder.capture_frame(sim.snapshot(), list(sim.ticks)[:30])
            self._refresh_open_order_queues(target_sym)
            if self.alerts.rules:
                self.evaluate_alerts(target_sym)

        await self._broadcast_state_frame(include_account=True)
        return self.get_system_status()

    async def set_kline_campaign_stage_async(self, req: SetCampaignStageRequest) -> KlineCampaignResponse:
        """Director sandbox: switch a symbol's Main-Force K-line campaign stage immediately for interactive training."""
        meta = await self.ensure_symbol(req.symbol)
        sim = self.sim_engines[meta.symbol]
        snap = sim.set_kline_campaign_stage(req.stage)
        await self._broadcast_state_frame(include_account=False)
        return KlineCampaignResponse(**snap)

    async def get_kline_campaign_async(self, symbol: str) -> KlineCampaignResponse:
        """Inspect a stock's Multi-Day Main-Force K-Line Campaign stage, MA5/10/20 structure, today's K-line script & craftsmanship score."""
        meta = await self.ensure_symbol(symbol)
        sim = self.sim_engines[meta.symbol]
        if len(sim.klines_1d) < 15:
            try:
                bars = await self.get_klines_async(meta.symbol, period="1d")
                if bars:
                    sim.kline_campaign.sync_from_history(bars, cap_tier=sim._cap_tier(), prev_day_board_outcome=sim.prev_day_board_outcome)
            except Exception:
                pass
        return KlineCampaignResponse(**sim.get_kline_campaign_snapshot())

    def get_mainline_rotation(self) -> MarketMainlineResponse:
        """Inspect current multi-day A-share sector mainline theme, leader stock, seesaw counter-sector & rotation history."""
        sec_map: dict[str, list[str]] = {}
        for s in self.watchlist:
            if s in self.metas:
                sec = self._enrich_thematic_sector(s)
                sec_map.setdefault(sec, []).append(s)
        self.mainline_rotator.ensure_initialized(sec_map)
        d = self.mainline_rotator.snapshot_dict(self.account.trading_day, self.metas)
        d["timestamp"] = time.time()
        return MarketMainlineResponse(**d)

    def _compute_sim_breadth_counts(self) -> dict[str, Any]:
        up_cnt = 0
        dn_cnt = 0
        fl_cnt = 0
        lu_cnt = 0
        ld_cnt = 0
        br_cnt = 0
        tot_turn = 0.0
        chgs: list[float] = []
        b_lu = b_hi = b_mid = b_slight_up = b_slight_dn = b_mid_dn = b_lo = 0

        for sym, sim in self.sim_engines.items():
            meta = self.metas.get(sym)
            if not meta or is_market_index_symbol(sym, meta.name):
                continue
            self._enrich_thematic_sector(sym)
            lp = from_cents(sim.last_price_cents)
            pc = max(0.01, float(sim.meta.prev_close or meta.prev_close))
            chg = ((lp - pc) / pc) * 100.0
            chgs.append(chg)
            tot_turn += max(0.0, float(sim.total_turnover))
            is_lu = (sim.last_price_cents >= sim.book.limit_up_cents and len(sim.book.asks) == 0)
            is_ld = (sim.last_price_cents <= sim.book.limit_down_cents and len(sim.book.bids) == 0)
            if is_lu:
                lu_cnt += 1
                b_lu += 1
            elif is_ld:
                ld_cnt += 1
                b_lo += 1
            elif chg >= 5.0:
                b_hi += 1
            elif chg >= 2.0:
                b_mid += 1
            elif chg > 0.05:
                b_slight_up += 1
            elif chg >= -2.0:
                b_slight_dn += 1
            elif chg >= -5.0:
                b_mid_dn += 1
            else:
                b_lo += 1

            if chg > 0.05:
                up_cnt += 1
            elif chg < -0.05:
                dn_cnt += 1
            else:
                fl_cnt += 1
            if sim.broken_board_count > 0 or sim.board_state in ("BROKEN_BATTLE", "BIG_NOODLE_DUMP"):
                br_cnt += 1

        chgs.sort()
        med_chg = round(chgs[len(chgs) // 2], 2) if chgs else 0.0
        return {
            "total": len(chgs),
            "up": up_cnt,
            "down": dn_cnt,
            "flat": fl_cnt,
            "limit_up": lu_cnt,
            "limit_down": ld_cnt,
            "broken": br_cnt,
            "turnover_yi": round(tot_turn / 1e8, 2),
            "median_chg": med_chg,
            "buckets": [
                SimBreadthBucket(label="涨停", count=b_lu, tone="up"),
                SimBreadthBucket(label=">5%", count=b_hi, tone="up"),
                SimBreadthBucket(label="2~5%", count=b_mid, tone="up"),
                SimBreadthBucket(label="0~2%", count=b_slight_up, tone="up"),
                SimBreadthBucket(label="0~-2%", count=b_slight_dn, tone="down"),
                SimBreadthBucket(label="-2~-5%", count=b_mid_dn, tone="down"),
                SimBreadthBucket(label="<-5%/跌停", count=b_lo, tone="down"),
            ],
        }

    def get_sim_market_breadth(self) -> SimMarketBreadthResponse:
        """Real-time A-share simulation market breadth, 7-bin return histogram, sentiment gauge & Advance-Decline Line (腾落指数 ADL)."""
        c = self._compute_sim_breadth_counts()
        tot = max(1, c["total"])
        up_ratio = round((c["up"] / tot) * 100.0, 1)
        lu_attempts = c["limit_up"] + c["broken"]
        br_rate = round((c["broken"] / lu_attempts) * 100.0, 1) if lu_attempts > 0 else 0.0

        # Composite A-share sentiment gauge (0..100): breadth ratio + median return + limit-up/down balance - broken-board penalty
        raw_sent = (
            up_ratio * 0.58
            + max(-18.0, min(18.0, c["median_chg"] * 5.2))
            + 20.0
            + min(16.0, c["limit_up"] * 4.0)
            - min(16.0, c["limit_down"] * 5.0)
            - min(12.0, br_rate * 0.14)
        )
        sent = round(max(4.0, min(98.0, raw_sent)), 1)
        if sent >= 78.0:
            sent_lbl = "主升情绪高潮"
        elif sent >= 62.0:
            sent_lbl = "赚钱效应良好"
        elif sent >= 42.0:
            sent_lbl = "震荡平衡分歧"
        elif sent >= 26.0:
            sent_lbl = "弱势亏钱退潮"
        else:
            sent_lbl = "情绪冰点试错"

        ml = self.get_mainline_rotation()
        cur_adl = self._adl_cumulative + (c["up"] - c["down"])
        hist = list(self._adl_history)
        cur_day = self.account.trading_day
        live_pt = AdlPoint(
            day=cur_day,
            label=f"D{cur_day}(实时)",
            adl=cur_adl,
            up_count=c["up"],
            down_count=c["down"],
            limit_up_count=c["limit_up"],
        )
        hist_out = [p for p in hist if p.day != cur_day] + [live_pt]
        summary = (
            f"D{cur_day} 全市场情绪 {sent:.0f}/100（{sent_lbl}）：上涨 {c['up']} 家 / 下跌 {c['down']} 家（涨停 {c['limit_up']} / 跌停 {c['limit_down']}），"
            f"涨跌幅中位数 {c['median_chg']:+.2f}%，腾落指数 ADL={cur_adl:+d}，主线「{ml.active_mainline_sector}」。"
        )
        return SimMarketBreadthResponse(
            timestamp=time.time(),
            trading_day=cur_day,
            total_count=c["total"],
            up_count=c["up"],
            down_count=c["down"],
            flat_count=c["flat"],
            up_ratio_pct=up_ratio,
            median_change_pct=c["median_chg"],
            limit_up_count=c["limit_up"],
            limit_down_count=c["limit_down"],
            broken_board_count=c["broken"],
            broken_board_rate_pct=br_rate,
            total_turnover_yi=c["turnover_yi"],
            sentiment_score=sent,
            sentiment_label=sent_lbl,
            active_mainline_sector=ml.active_mainline_sector,
            mainline_phase_cn=ml.mainline_phase_cn,
            mainline_leader_name=ml.mainline_leader_name,
            defensive_counter_sector=ml.defensive_counter_sector,
            buckets=c["buckets"],
            adl_current=cur_adl,
            adl_history=hist_out[-30:],
            summary=summary,
        )

    async def get_market_kline_audit_async(self, symbols: Optional[list[str]] = None) -> MarketKlineAuditResponse:
        """Audit multi-day Main-Force K-Line Craftsmanship across ALL watchlist stocks (stage diversity, active setups, mainline & scores)."""
        index_codes = {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
        if symbols:
            syms = [normalize_symbol(s) for s in symbols]
        else:
            syms = []
            for raw_s in self.watchlist:
                ns = normalize_symbol(raw_s)
                meta_s = self.metas.get(ns)
                if ns in index_codes or (meta_s is not None and "指数" in meta_s.name):
                    continue
                syms.append(ns)
        items: list[KlineCampaignResponse] = []
        stage_dist: dict[str, int] = {}
        ma_dist: dict[str, int] = {}
        active_setups = 0
        for s in syms:
            try:
                kc = await self.get_kline_campaign_async(s)
                items.append(kc)
                stage_dist[kc.stage] = stage_dist.get(kc.stage, 0) + 1
                ma_dist[kc.ma_alignment] = ma_dist.get(kc.ma_alignment, 0) + 1
                if kc.active_setup != "NONE":
                    active_setups += 1
            except Exception:
                continue
        ml = self.get_mainline_rotation()
        avg_sc = round(sum(x.kline_craftsmanship_score for x in items) / len(items), 1) if items else 0.0
        summary = (
            f"全市场 {len(items)} 只股票主力多日画线体检（D{self.account.trading_day}，当前主线「{ml.active_mainline_sector}」{ml.mainline_phase_cn}）："
            f"K线做盘工艺均分 {avg_sc:.1f}/100，触发高阶多日组合剧本 {active_setups} 只，阶段分布：{stage_dist}。"
        )
        return MarketKlineAuditResponse(
            timestamp=time.time(),
            trading_day=self.account.trading_day,
            symbols_count=len(items),
            avg_kline_craftsmanship_score=avg_sc,
            stage_distribution=stage_dist,
            ma_alignment_distribution=ma_dist,
            active_setups_count=active_setups,
            active_mainline_sector=ml.active_mainline_sector,
            mainline_phase=ml.mainline_phase,
            mainline_leader_symbol=ml.mainline_leader_symbol,
            defensive_counter_sector=ml.defensive_counter_sector,
            items=items,
            summary=summary,
        )

    async def simulate_multi_days_async(self, req: SimulateDaysRequest) -> SimulateDaysResponse:
        """
        Run authentic multi-day consecutive trading simulation across ALL watchlist stocks (or requested symbols)
        with synchronized A-share Sector Mainline Rotation (龙头先行->补涨共振->高低切换) + per-stock Main-Force K-Line Campaign!
        """
        index_codes = {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
        target_syms: list[str] = []
        raw_list = req.symbols if req.symbols else list(self.watchlist)
        for raw in raw_list:
            try:
                m = await self.ensure_symbol(raw)
                if not req.symbols and (m.symbol in index_codes or "指数" in m.name):
                    continue
                if m.symbol not in target_syms:
                    target_syms.append(m.symbol)
            except Exception:
                continue

        if not target_syms:
            target_syms = [
                s for s in self.watchlist
                if s not in index_codes and (s not in self.metas or "指数" not in self.metas[s].name)
            ] or list(self.watchlist)

        start_prices = {s: from_cents(self.sim_engines[s].last_price_cents) for s in target_syms if s in self.sim_engines}
        start_stages = {
            s: CAMPAIGN_STAGE_LABELS.get(self.sim_engines[s].kline_campaign.stage, self.sim_engines[s].kline_campaign.stage)
            for s in target_syms
            if s in self.sim_engines
        }
        day_before = self.account.trading_day
        eq_before = round(self.get_account_snapshot().total_equity, 2)
        all_triggered_algos: list[TriggeredAlgoSummary] = []
        all_corporate_catalysts: list[CorporateCatalystSummary] = []
        catalyst_seen_syms: set[str] = set()
        from backend.engine.kline_campaign import roll_multiday_corporate_catalyst

        # Synchronize multi-day progression day-by-day across ALL stocks via persistent Sector Mainline Rotation & Seesaw!
        sub_engines = {s: self.sim_engines[s] for s in target_syms if s in self.sim_engines}
        ref_sim = next(iter(sub_engines.values()), None)
        start_date_str = ref_sim.sim_clock.strftime("%Y-%m-%d") if ref_sim else ""
        equity_curve: list[SimulateDaysEquityPoint] = [
            SimulateDaysEquityPoint(
                day=day_before,
                sim_date=start_date_str,
                total_equity=eq_before,
                equity_pct=0.0,
                benchmark_pct=0.0,
                alpha_pct=0.0,
            )
        ]
        peak_eq = max(1.0, eq_before)
        max_dd_pct = 0.0
        limit_up_days: dict[str, int] = {s: 0 for s in target_syms}
        limit_down_days: dict[str, int] = {s: 0 for s in target_syms}
        for _d in range(req.days):
            bias_map = self.mainline_rotator.advance_day_and_sync_campaigns(
                sim_engines=sub_engines,
                metas=self.metas,
                trading_day=self.account.trading_day,
            )
            for s, sim in sub_engines.items():
                # User-Aware Adversarial Main-Force Multi-Day Counter-Play: check if user holds heavy stake in this stock!
                pos = self.account.positions.get(s)
                if pos and pos.total_qty > 0:
                    cur_px = from_cents(sim.last_price_cents)
                    pos_rmb = cur_px * pos.total_qty
                    pnl_pct = ((cur_px - pos.avg_cost) / max(0.01, pos.avg_cost)) * 100.0 if pos.avg_cost > 0 else 0.0
                    sim.kline_campaign.apply_user_position_counterplay(
                        user_pos_rmb=pos_rmb,
                        daily_adv_rmb=sim._effective_daily_turnover_rmb(),
                        user_pnl_pct=pnl_pct,
                    )
                else:
                    sim.kline_campaign.apply_user_position_counterplay(0.0, sim._effective_daily_turnover_rmb(), 0.0)
                cat = None
                if s not in catalyst_seen_syms:
                    m_meta = self.metas.get(s)
                    cat = roll_multiday_corporate_catalyst(
                        sim._catalyst_rng,
                        symbol=s,
                        name=m_meta.name if m_meta else s,
                        board=m_meta.board if m_meta else "MAIN",
                        limit_pct=m_meta.limit_pct if m_meta else 0.10,
                        stage=sim.kline_campaign.stage,
                    )
                pc_before_day = max(0.01, float(sim.meta.prev_close))
                sim.advance_trading_day(
                    complete_unfinished_day=True,
                    market_day_bias_pct=bias_map.get(s, 0.0),
                    corporate_catalyst=cat,
                )
                if cat is not None:
                    catalyst_seen_syms.add(s)
                    last_bar = sim._sim_daily_bars[-1] if sim._sim_daily_bars else None
                    day_ret = (
                        round(((last_bar.close - pc_before_day) / pc_before_day) * 100.0, 2)
                        if last_bar is not None
                        else round(float(cat["close_target_pct"]) * 100.0, 2)
                    )
                    all_corporate_catalysts.append(
                        CorporateCatalystSummary(
                            trading_day=self.account.trading_day,
                            sim_date=last_bar.time[:10] if last_bar is not None else "",
                            symbol=s,
                            name=self.metas[s].name if s in self.metas else s,
                            event_tag=str(cat["event_tag"]),
                            direction=cat["direction"],
                            gap_pct=round(float(cat["open_gap_pct"]) * 100.0, 2),
                            day_return_pct=day_ret,
                            volume_mult=float(cat.get("vol_mult", 1.5)),
                            headline=str(cat.get("headline", "")),
                        )
                    )
            # Record exact completed trading day's Advance-Decline Line (腾落指数 ADL) & limit-board counts!
            d_up = d_dn = d_lu = 0
            for _s, _sim in sub_engines.items():
                if len(_sim.klines_1d) >= 2:
                    c_now = float(_sim.klines_1d[-1].close)
                    c_prev = max(0.01, float(_sim.klines_1d[-2].close))
                    d_ret = ((c_now - c_prev) / c_prev) * 100.0
                    lim_thresh = max(4.8, float(_sim.meta.limit_pct) * 100.0 - 0.15)
                    if d_ret > 0.05:
                        d_up += 1
                    elif d_ret < -0.05:
                        d_dn += 1
                    if _sim.prev_day_board_outcome == "LIMIT_UP_SEALED" or d_ret >= lim_thresh:
                        d_lu += 1
                        limit_up_days[_s] = limit_up_days.get(_s, 0) + 1
                    elif _sim.prev_day_board_outcome == "LIMIT_DOWN_SEALED" or d_ret <= -lim_thresh:
                        limit_down_days[_s] = limit_down_days.get(_s, 0) + 1
            self._adl_cumulative += (d_up - d_dn)
            cur_d_num = self.account.trading_day
            self._adl_history.append(
                AdlPoint(
                    day=cur_d_num,
                    label=f"D{cur_d_num}",
                    adl=self._adl_cumulative,
                    up_count=d_up,
                    down_count=d_dn,
                    limit_up_count=d_lu,
                )
            )
            if req.advance_account_day:
                # First check whether today's completed bar triggered any active OCO / Conditional / Trailing-Stop orders
                # (respecting A-share T+1: shares bought on D1 stay locked during D1 and unlock below for D2+!)
                all_triggered_algos.extend(await self._evaluate_multiday_algo_triggers(target_syms))
                self.account.advance_trading_day(self._latest_price_map())
                self.arena.advance_trading_day(self._latest_price_map())
            else:
                all_triggered_algos.extend(await self._evaluate_multiday_algo_triggers(target_syms))

            # Record daily equity curve vs equal-weight pool benchmark + running Max Drawdown!
            eq_day = round(self.get_account_snapshot().total_equity, 2)
            eq_day_pct = round(((eq_day - eq_before) / max(1.0, eq_before)) * 100.0, 2) if eq_before > 0 else 0.0
            bench_rets = [
                ((from_cents(_sim.last_price_cents) - max(0.01, start_prices[_s])) / max(0.01, start_prices[_s])) * 100.0
                for _s, _sim in sub_engines.items()
                if _s in start_prices and start_prices[_s] > 0
            ]
            bench_day_pct = round(sum(bench_rets) / len(bench_rets), 2) if bench_rets else 0.0
            if eq_day > peak_eq:
                peak_eq = eq_day
            dd_now = ((peak_eq - eq_day) / max(1.0, peak_eq)) * 100.0
            if dd_now > max_dd_pct:
                max_dd_pct = dd_now
            sim_d_str = ref_sim.sim_clock.strftime("%Y-%m-%d") if ref_sim else ""
            equity_curve.append(
                SimulateDaysEquityPoint(
                    day=self.account.trading_day if req.advance_account_day else (day_before + _d + 1),
                    sim_date=sim_d_str,
                    total_equity=eq_day,
                    equity_pct=eq_day_pct,
                    benchmark_pct=bench_day_pct,
                    alpha_pct=round(eq_day_pct - bench_day_pct, 2),
                )
            )

        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)

        items: list[SimulateDaysSymbolSummary] = []
        for s in target_syms:
            sim = self.sim_engines.get(s)
            if sim is None:
                continue
            snap = sim.get_kline_campaign_snapshot()
            sp = max(0.01, start_prices.get(s, snap["last_price"]))
            ep = float(snap["last_price"])
            ret_pct = round(((ep - sp) / sp) * 100.0, 2)
            items.append(
                SimulateDaysSymbolSummary(
                    symbol=s,
                    name=self.metas[s].name,
                    cap_tier=sim._cap_tier(),
                    board=self.metas[s].board,
                    sector=self.metas[s].sector or "综合",
                    start_price=round(sp, 2),
                    end_price=round(ep, 2),
                    total_return_pct=ret_pct,
                    stage_before_cn=start_stages.get(s, ""),
                    stage_after=snap["stage"],
                    stage_after_cn=snap["stage_cn"],
                    ma_alignment=snap["ma_alignment"],
                    kline_craftsmanship_score=float(snap["kline_craftsmanship_score"]),
                    detected_patterns=list(snap["detected_patterns"]),
                    sim_bars_count=len(sim._sim_daily_bars),
                    limit_up_days=limit_up_days.get(s, 0),
                    limit_down_days=limit_down_days.get(s, 0),
                )
            )

        ml = self.get_mainline_rotation()
        avg_craft = round(sum(x.kline_craftsmanship_score for x in items) / len(items), 1) if items else 0.0
        eq_after = round(self.get_account_snapshot().total_equity, 2)
        eq_ret_pct = round(((eq_after - eq_before) / max(1.0, eq_before)) * 100.0, 2) if eq_before > 0 else 0.0
        stage_transitions: list[str] = []
        for it in items:
            prev_st = start_stages.get(it.symbol, "")
            if prev_st and prev_st != it.stage_after_cn:
                stage_transitions.append(f"{it.name}({it.symbol}): {prev_st} → {it.stage_after_cn}")
        trig_hint = f"，期间自动触发 {len(all_triggered_algos)} 笔条件/OCO单" if all_triggered_algos else ""
        summary = (
            f"连续模拟 {req.days} 个交易日完成（D{day_before}→D{self.account.trading_day}，覆盖 {len(items)} 只标的，"
            f"主线「{ml.active_mainline_sector}」{ml.mainline_phase_cn}{trig_hint}）：账户净值 {eq_ret_pct:+.2f}%，K线做盘工艺均分 {avg_craft:.1f}/100。"
        )
        return SimulateDaysResponse(
            timestamp=time.time(),
            days_simulated=req.days,
            trading_day_before=day_before,
            trading_day_after=self.account.trading_day,
            symbols_count=len(items),
            avg_kline_craftsmanship_score=avg_craft,
            account_equity_before=eq_before,
            account_equity_after=eq_after,
            account_return_pct=eq_ret_pct,
            benchmark_return_pct=equity_curve[-1].benchmark_pct if equity_curve else 0.0,
            max_drawdown_pct=round(max_dd_pct, 2),
            equity_curve=equity_curve,
            mainline_sector=ml.active_mainline_sector,
            mainline_phase_cn=ml.mainline_phase_cn,
            stage_transitions=stage_transitions[:16],
            triggered_algos=all_triggered_algos,
            corporate_catalysts=all_corporate_catalysts[:12],
            total_limit_up_hits=sum(limit_up_days.values()),
            total_limit_down_hits=sum(limit_down_days.values()),
            items=items,
            summary=summary,
        )

    async def _evaluate_multiday_algo_triggers(self, target_syms: list[str]) -> list[TriggeredAlgoSummary]:
        """
        Evaluate ACTIVE CONDITIONAL / OCO / TRAILING_STOP tasks against each just-completed simulated day's
        `[open, high, low, close]` range during multi-day fast-forward (`+5日` / `切次日`).
        Honors A-share T+1 sellability and atomically cancels the sibling OCO leg on trigger!
        """
        sym_set = set(target_syms)
        triggered_list: list[TriggeredAlgoSummary] = []
        # Collect candidate hits so if both legs of an OCO group touch in the same wide candle,
        # we pick the authentic first-hit leg (open gap priority -> conservative candle direction).
        candidates: list[tuple[str, float, str]] = []
        for tid in list(self.algo_sequence):
            t = self.algo_tasks.get(tid)
            if not t or t.status != "ACTIVE" or t.symbol not in sym_set:
                continue
            sim = self.sim_engines.get(t.symbol)
            if not sim:
                continue
            bars = sim._sim_daily_bars if len(sim._sim_daily_bars) >= 2 else sim.klines_1d
            if len(bars) < 2:
                continue
            bar = bars[-2]
            if t.side == Side.SELL and self.account.t_plus_1_enabled:
                pos = self.account.positions.get(t.symbol)
                if not pos or pos.available_qty(True) < t.total_quantity:
                    continue

            if t.kind == "TRAILING_STOP" and t.trail_pct and t.trail_pct > 0:
                hwm = max(float(t.high_water_mark or bar.open), float(bar.high))
                t.high_water_mark = round(hwm, 2)
                stop_px = round(hwm * (1.0 - float(t.trail_pct) / 100.0), 2)
                t.trigger_price = stop_px
                if bar.low <= stop_px:
                    candidates.append((tid, min(stop_px, float(bar.open)), f"多日推演日内低点¥{bar.low:.2f}触及移动止损¥{stop_px:.2f}"))
            elif t.kind == "CONDITIONAL" and t.trigger_price is not None:
                tp = float(t.trigger_price)
                if t.trigger_op == "GTE" and bar.high >= tp:
                    candidates.append((tid, max(tp, float(bar.open)), f"多日推演日内高点¥{bar.high:.2f}触发止盈/条件≥¥{tp:.2f}"))
                elif t.trigger_op == "LTE" and bar.low <= tp:
                    candidates.append((tid, min(tp, float(bar.open)), f"多日推演日内低点¥{bar.low:.2f}触发止损/条件≤¥{tp:.2f}"))

        for tid, _exec_px, why in candidates:
            t = self.algo_tasks.get(tid)
            if not t or t.status != "ACTIVE":
                continue
            child = await self.place_order(
                PlaceOrderRequest(
                    symbol=t.symbol,
                    side=t.side,
                    order_type=OrderType.MARKET_IOC,
                    quantity=t.total_quantity,
                    source=t.source if t.source != "HUMAN" else f"ALGO:{t.task_id}",
                    reason=why,
                )
            )
            t.child_order_ids.append(child.order_id)
            t.slices_done = 1
            t.executed_quantity += child.filled_quantity
            if child.status == OrderStatus.REJECTED:
                t.status = "FAILED"
                t.last_message = f"{why}，但子单被拒：{child.reject_reason}"
            else:
                t.status = "COMPLETED"
                t.last_message = f"{why} -> 成交 {child.filled_quantity // 100}手 @ ¥{child.avg_fill_price:.2f}"
                triggered_list.append(
                    TriggeredAlgoSummary(
                        task_id=t.task_id,
                        symbol=t.symbol,
                        name=t.name,
                        kind="OCO" if t.oco_group_id else t.kind,
                        side=t.side.value,
                        trigger_price=float(t.trigger_price or 0.0),
                        fill_price=float(child.avg_fill_price or 0.0),
                        filled_qty=int(child.filled_quantity),
                        trading_day=self.account.trading_day,
                        reason=why,
                    )
                )
            if t.oco_group_id:
                for other_id, other in self.algo_tasks.items():
                    if other_id != t.task_id and other.oco_group_id == t.oco_group_id and other.status == "ACTIVE":
                        other.status = "CANCELLED"
                        other.last_message = f"OCO 另一侧 ({t.task_id}) 已在多日推演中触发，自动联动撤销"
        return triggered_list

    async def advance_trading_day(
        self,
        complete_unfinished_day: bool = False,
        start_in_auction: bool = False,
    ) -> dict[str, Any]:
        await self.cancel_all_open_orders(force=True)
        for b in self.arena.bots.values():
            for o in list(b.account.get_orders(active_only=True)):
                await self.cancel_arena_order(b, o.order_id)
        if self.mode == MarketMode.SIM:
            # Record closing Advance-Decline Line (腾落指数 ADL) snapshot before rolling to the next trading day!
            day_c = self._compute_sim_breadth_counts()
            self._adl_cumulative += (day_c["up"] - day_c["down"])
            cur_d_num = self.account.trading_day
            self._adl_history.append(
                AdlPoint(
                    day=cur_d_num,
                    label=f"D{cur_d_num}",
                    adl=self._adl_cumulative,
                    up_count=day_c["up"],
                    down_count=day_c["down"],
                    limit_up_count=day_c["limit_up"],
                )
            )
            bias_map = (
                self.mainline_rotator.advance_day_and_sync_campaigns(
                    sim_engines=self.sim_engines,
                    metas=self.metas,
                    trading_day=self.account.trading_day,
                )
                if complete_unfinished_day
                else {}
            )
            for sym, sim in self.sim_engines.items():
                if complete_unfinished_day:
                    pos = self.account.positions.get(sym)
                    if pos and pos.total_qty > 0:
                        cur_px = from_cents(sim.last_price_cents)
                        pos_rmb = cur_px * pos.total_qty
                        pnl_pct = ((cur_px - pos.avg_cost) / max(0.01, pos.avg_cost)) * 100.0 if pos.avg_cost > 0 else 0.0
                        sim.kline_campaign.apply_user_position_counterplay(
                            user_pos_rmb=pos_rmb,
                            daily_adv_rmb=sim._effective_daily_turnover_rmb(),
                            user_pnl_pct=pnl_pct,
                        )
                    else:
                        sim.kline_campaign.apply_user_position_counterplay(0.0, sim._effective_daily_turnover_rmb(), 0.0)
                sim.advance_trading_day(
                    complete_unfinished_day=complete_unfinished_day,
                    market_day_bias_pct=bias_map.get(sym, 0.0),
                    start_in_auction=start_in_auction,
                )
            if complete_unfinished_day:
                await self._evaluate_multiday_algo_triggers(list(self.sim_engines.keys()))
        latest_map = self._latest_price_map()
        active_sim = self.sim_engines.get(self.active_symbol)
        next_day_num = self.account.trading_day + 1
        day_lbl = (
            f"{active_sim.sim_clock.strftime('%m-%d')}(D{next_day_num})"
            if active_sim is not None
            else f"D{next_day_num}"
        )
        self.account.advance_trading_day(latest_map, sim_date_label=day_lbl)
        self.arena.advance_trading_day(latest_map, mgr=self, sim_date_label=day_lbl)
        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)
        return {
            "trading_day": self.account.trading_day,
            "account": self.get_account_snapshot().model_dump(),
        }

    async def reset_account(
        self,
        initial_cash: float = 1_000_000.0,
        min_commission: Optional[float] = None,
        commission_rate: Optional[float] = None,
    ) -> AccountSnapshot:
        await self.cancel_all_open_orders(force=True)
        if min_commission is not None:
            self.account.fee_config.min_commission = max(0.0, float(min_commission))
        if commission_rate is not None:
            self.account.fee_config.commission_rate = max(0.0, float(commission_rate))
        self.account.reset(initial_cash)
        self.algo_tasks.clear()
        self.algo_sequence.clear()
        self.surveillance.acknowledge_and_reset(reset_score=True)
        # Re-seed multi-day mainline rotation & per-stock K-line campaigns with fresh entropy on account reset
        # so starting a new run always paints an original, unpredictable A-share cycle!
        base_ns = time.time_ns() & 0xFFFFFFFF
        self.mainline_rotator.randomize_session(seed=base_ns)
        for idx, sim in enumerate(self.sim_engines.values()):
            sim.kline_campaign.rng = random.Random(base_ns ^ ((idx + 1) * 2654435761))
        self._adl_history.clear()
        self._adl_cumulative = 0
        self._save_state(force=True)
        await self._broadcast_state_frame(include_account=True)
        return self.get_account_snapshot()

    def set_active_symbol(self, raw_symbol: str) -> str:
        sym = normalize_symbol(raw_symbol)
        if sym in self.metas:
            self.active_symbol = sym
        return self.active_symbol

    def get_system_status(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "paused": self.paused,
            "speed": self.speed,
            "active_symbol": self.active_symbol,
            "live_connected": self._live_connected,
            "cn_market_status": get_cn_market_status(),
            "allow_live_after_hours": self.allow_live_after_hours,
            "t_plus_1_enabled": self.account.t_plus_1_enabled,
            "price_cage_enabled": self.price_cage_enabled,
            "risk_enabled": self.risk_enabled,
            "max_single_position_pct": self.max_single_position_pct,
            "max_daily_loss_pct": self.max_daily_loss_pct,
            "latency_ms": self.latency_ms,
            "default_stp_mode": self.default_stp_mode,
            "trading_day": self.account.trading_day,
            "demo_bot_enabled": self.demo_bot_enabled,
            "demo_bot_symbol": self.demo_bot_symbol,
            "surveillance_level": self.surveillance.current_level(),
            "surveillance_risk_score": self.surveillance.risk_score,
        }

    def get_surveillance_status(self) -> SurveillanceStatusResponse:
        return self.surveillance.get_status()

    def update_surveillance_config(self, req: SurveillanceConfigRequest) -> SurveillanceStatusResponse:
        if req.enabled is not None:
            self.surveillance.enabled = bool(req.enabled)
        if req.enforcement_enabled is not None:
            self.surveillance.enforcement_enabled = bool(req.enforcement_enabled)
        if req.strict_mode is not None:
            self.surveillance.strict_mode = bool(req.strict_mode)
        if req.acknowledge_and_reset:
            self.surveillance.acknowledge_and_reset(reset_score=True)
        return self.surveillance.get_status()

    async def start_recording(self, req: RecordingStartRequest) -> RecordingStatusResponse:
        syms: list[str] = []
        for raw in req.symbols or [self.active_symbol]:
            meta = await self.ensure_symbol(raw)
            if meta.symbol not in syms:
                syms.append(meta.symbol)
        src_mode = ("LIVE" if self.mode == MarketMode.LIVE else "SIM") if req.source_mode == "AUTO" else req.source_mode
        self.recorder.start(syms, note=req.note, max_frames=req.max_frames, source_mode=src_mode)
        # Immediately capture initial baseline frame (frame 0) from LIVE exchange book or SIM book!
        if src_mode == "LIVE":
            missing = [s for s in syms if s in self.live_engines and self.live_engines[s].last_quote is None]
            if missing:
                qmap = await self.feed.fetch_quotes_batch(missing)
                for s, q in qmap.items():
                    if s in self.live_engines:
                        self.live_engines[s].on_quote(q)
            for s in syms:
                if s in self.live_engines:
                    live = self.live_engines[s]
                    self.recorder.capture_frame(live.snapshot(), list(live.ticks)[:30])
        else:
            for s in syms:
                self.recorder.capture_frame(self.get_orderbook(s), self.get_ticks(s, limit=30))
        return self.recorder.status()

    def stop_recording(self) -> Optional[RecordingSessionSummary]:
        return self.recorder.stop()

    async def step_replay(self, session_id: str, req: ReplayStepRequest) -> ReplayStepResponse:
        """Deterministically apply N recorded L2 frames directly into SimStockEngine(s)."""
        meta, batch, cursor, total = self.recorder.pop_replay_frames(
            session_id, steps=req.steps, reset=req.reset, frame_index=req.frame_index
        )
        last_sym: Optional[str] = None
        last_px: Optional[float] = None
        last_t: Optional[str] = None
        last_frame_payload: Optional[dict[str, Any]] = None
        for frame in batch:
            sym = normalize_symbol(str(frame.get("symbol") or self.active_symbol))
            if sym not in self.sim_engines:
                try:
                    await self.ensure_symbol(sym)
                except Exception:
                    continue
            sim = self.sim_engines.get(sym)
            if sim is not None:
                sim.apply_replay_frame(frame)
                self._refresh_open_order_queues(sym)
                last_sym = sym
                last_px = float(frame.get("last_price") or 0.0)
                last_t = str(frame.get("sim_time_str") or "")
                last_frame_payload = {
                    "symbol": sym,
                    "name": self.metas[sym].name if sym in self.metas else sym,
                    "sim_time_str": last_t,
                    "last_price": last_px,
                    "prev_close": float(frame.get("prev_close") or 0.0),
                    "market_regime": str(frame.get("market_regime") or ""),
                    "asks": list(frame.get("asks") or [])[:5],
                    "bids": list(frame.get("bids") or [])[:5],
                    "new_ticks": list(frame.get("new_ticks") or [])[-8:],
                }
        if batch:
            await self._broadcast_state_frame(include_account=False)
        return ReplayStepResponse(
            session_id=meta.session_id,
            cursor=cursor,
            total_frames=total,
            done=(cursor >= total),
            frames_applied=len(batch),
            last_frame_symbol=last_sym,
            last_frame_price=last_px,
            last_frame_time=last_t,
            frame=last_frame_payload,
        )

    def get_system_metrics(self) -> SystemMetricsResponse:
        orders = list(self.account.orders.values())
        filled_n = sum(1 for o in orders if o.filled_quantity > 0)
        rejected_n = sum(1 for o in orders if o.status == OrderStatus.REJECTED)
        active_algos = sum(1 for t in self.algo_tasks.values() if t.status == "ACTIVE")
        return SystemMetricsResponse(
            uptime_sec=round(time.time() - self.started_at, 2),
            mode=self.mode.value,
            active_symbol=self.active_symbol,
            watchlist_count=len(self.watchlist),
            ws_subscribers=len(self._ws_callbacks),
            default_stp_mode=self.default_stp_mode,
            sim_ticks_processed=self.sim_ticks_processed,
            orders_total=len(orders),
            orders_filled=filled_n,
            orders_rejected=rejected_n,
            fills_total=len(self.account.fills),
            stp_events_count=self.stp_events_count,
            active_algo_tasks=active_algos,
            arena_enabled=any(b.enabled for b in self.arena.bots.values()),
            webhooks_registered=len(self.hub.list_webhooks()),
            webhook_deliveries_ok=self.hub.deliveries_ok,
            webhook_deliveries_failed=self.hub.deliveries_failed,
            audit_events_buffered=len(self.hub._audit_events),
            cache_entries={
                "klines": len(self._kline_cache),
                "financials": len(self._financials_cache),
                "capital_flow": len(self._capital_flow_cache),
                "lhb_margin": len(self._lhb_margin_cache),
                "sector_flows": len(self._sector_flows_cache),
            },
        )

    def get_radar_alerts(self, limit: int = 24, category: str = "ALL") -> RadarAlertsResponse:
        """
        同花顺「全自选短线异动雷达 (Short-Line Anomaly Radar)」:
        Scans all watchlist engines in <0.5ms and synthesizes real-time prioritized cross-market events:
          - BOARD: 涨停封板 / 跌停封死 / 炸板预警 / 封单加速撤单
          - MOMENTUM: 3分急拉 / 3分急跌 / 强势涨跌异动
          - FLOW: 主力盘口博弈(托盘/压盘/试盘/融资踩踏) / 量比放量 / 热度上榜
          - COMPLIANCE: 沪深交易所异常交易监管提醒
        """
        cat_filter = str(category or "ALL").upper()
        items: list[RadarAlertItem] = []
        board_cnt = 0
        mom_cnt = 0
        flow_cnt = 0

        for sym in list(self.watchlist):
            meta = self.metas.get(sym)
            sim = self.sim_engines.get(sym)
            if not meta or not sim:
                continue
            snap = sim.snapshot()
            t_str = snap.sim_time_str or "09:30:00"
            px = float(snap.last_price)
            chg = float(snap.change_pct)
            vr = float(snap.volume_ratio)
            r3m = float(getattr(sim, "_rapid_3m_change_pct", lambda: 0.0)())
            seal_amt = float(snap.seal_amount_yuan or 0.0)
            seal_delta = float(snap.seal_delta_lots_per_min or 0.0)

            # 1. Board / Limit-Up / Limit-Down / Broken-Board events (highest priority)
            if snap.is_limit_up:
                board_cnt += 1
                seal_txt = f"{seal_amt / 1e8:.2f}亿" if seal_amt >= 1e8 else f"{seal_amt / 1e4:.0f}万"
                delta_hint = " · ↘撤单防炸" if seal_delta <= -80 else (" · ↗加封" if seal_delta >= 80 else "")
                items.append(
                    RadarAlertItem(
                        id=f"board_up_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="BOARD",
                        tag="涨停封板",
                        severity="UP",
                        message=f"封单 {seal_txt} ({snap.seal_lots}手{delta_hint})",
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        seal_amount_yuan=seal_amt,
                        priority=96.0 + min(4.0, seal_amt / 1e8),
                    )
                )
            elif snap.is_limit_down:
                board_cnt += 1
                seal_txt = f"{seal_amt / 1e8:.2f}亿" if seal_amt >= 1e8 else f"{seal_amt / 1e4:.0f}万"
                items.append(
                    RadarAlertItem(
                        id=f"board_dn_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="BOARD",
                        tag="跌停封死",
                        severity="DOWN",
                        message=f"压单 {seal_txt} ({snap.seal_lots}手)",
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        seal_amount_yuan=seal_amt,
                        priority=95.0,
                    )
                )
            elif snap.broken_board_count > 0 or snap.board_state == "BROKEN":
                board_cnt += 1
                items.append(
                    RadarAlertItem(
                        id=f"board_brk_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="BOARD",
                        tag="炸板异动",
                        severity="WARN",
                        message=f"盘中开板 {max(1, snap.broken_board_count)} 次 · 现价 {px:.2f} ({chg:+.2f}%)",
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        seal_amount_yuan=seal_amt,
                        priority=92.0,
                    )
                )

            # 2. Rapid 3-minute surge/plunge or strong session move
            if abs(r3m) >= 0.65:
                mom_cnt += 1
                is_up = r3m > 0
                items.append(
                    RadarAlertItem(
                        id=f"mom3m_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="MOMENTUM",
                        tag="直线拉升" if is_up else "快速跳水",
                        severity="UP" if is_up else "DOWN",
                        message=f"3分钟 {r3m:+.2f}% · 散户涌入 {snap.retail_entry_rate_mult:.1f}x ({snap.visibility_label})",
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        priority=80.0 + min(12.0, abs(r3m) * 4.0),
                    )
                )
            elif abs(chg) >= 2.0:
                mom_cnt += 1
                is_up = chg > 0
                items.append(
                    RadarAlertItem(
                        id=f"momday_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="MOMENTUM",
                        tag="强势走高" if is_up else "明显承压",
                        severity="UP" if is_up else "DOWN",
                        message=f"日内 {chg:+.2f}% · 量比 {vr:.2f}x · 热度 {snap.attention_score:.0f}",
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        priority=68.0 + min(10.0, abs(chg) * 1.5),
                    )
                )

            # 3. Orderbook Game-Theory / Microstructure Flow Anomaly
            if snap.last_game_event:
                flow_cnt += 1
                ev_txt = str(snap.last_game_event)
                sev = "WARN" if any(k in ev_txt for k in ("撤单", "诱多", "压盘", "踩踏", "砸盘", "冰山")) else ("UP" if chg >= 0 else "DOWN")
                items.append(
                    RadarAlertItem(
                        id=f"game_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="FLOW",
                        tag="主力博弈",
                        severity=sev,  # type: ignore[arg-type]
                        message=ev_txt[:56],
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        priority=75.0,
                    )
                )
            elif vr >= 1.65 or snap.attention_score >= 48.0:
                flow_cnt += 1
                items.append(
                    RadarAlertItem(
                        id=f"flow_{sym}",
                        time_str=t_str,
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=px,
                        change_pct=chg,
                        category="FLOW",
                        tag="放量异动" if vr >= 1.65 else "人气升温",
                        severity="UP" if chg >= 0 else "DOWN",
                        message=f"量比 {vr:.2f}x · 委比 {snap.weibi_pct:+.1f}% · {snap.visibility_label}",
                        rapid_3m_pct=r3m,
                        volume_ratio=vr,
                        priority=56.0 + min(14.0, vr * 2.2) + snap.attention_score * 0.12,
                    )
                )

        # 4. Recent Exchange Surveillance Warnings (if user triggered any compliance alerts)
        for ev in list(getattr(self.surveillance, "events", []))[:4]:
            sym = str(getattr(ev, "symbol", "") or self.active_symbol)
            meta = self.metas.get(sym)
            sim = self.sim_engines.get(sym)
            px = from_cents(sim.last_price_cents) if sim else 0.0
            chg = round(((px - meta.prev_close) / meta.prev_close) * 100.0, 2) if (meta and meta.prev_close > 0 and px > 0) else 0.0
            items.append(
                RadarAlertItem(
                    id=f"surv_{getattr(ev, 'event_id', len(items))}",
                    time_str=str(getattr(ev, "sim_time_str", "") or "09:30:00"),
                    symbol=sym,
                    name=meta.name if meta else sym,
                    sector=meta.sector if meta else "综合",
                    price=px,
                    change_pct=chg,
                    category="COMPLIANCE",
                    tag="监管预警",
                    severity="WARN",
                    message=str(getattr(ev, "summary", "") or getattr(ev, "rule_name", "异常交易监控"))[:58],
                    priority=88.0,
                )
            )

        # Fallback: guarantee at least top-6 active watchlist leaders even during calm morning boot
        if len(items) < 6:
            seen = {it.symbol for it in items}
            ranked = []
            for sym in list(self.watchlist):
                if sym in seen or sym not in self.sim_engines or sym not in self.metas:
                    continue
                s_snap = self.sim_engines[sym].snapshot()
                ranked.append((abs(s_snap.change_pct) * 2.0 + s_snap.volume_ratio + abs(s_snap.weibi_pct) * 0.05, sym, s_snap))
            ranked.sort(key=lambda x: x[0], reverse=True)
            for sc, sym, s_snap in ranked[: max(0, 6 - len(items))]:
                meta = self.metas[sym]
                flow_cnt += 1
                items.append(
                    RadarAlertItem(
                        id=f"watch_{sym}",
                        time_str=s_snap.sim_time_str or "09:30:00",
                        symbol=sym,
                        name=meta.name,
                        sector=meta.sector,
                        price=float(s_snap.last_price),
                        change_pct=float(s_snap.change_pct),
                        category="FLOW",
                        tag="盘口活跃" if s_snap.change_pct >= 0 else "弱势震荡",
                        severity="UP" if s_snap.change_pct >= 0 else "DOWN",
                        message=f"量比 {s_snap.volume_ratio:.2f}x · 委比 {s_snap.weibi_pct:+.1f}% · 现价 {s_snap.last_price:.2f}",
                        volume_ratio=float(s_snap.volume_ratio),
                        priority=40.0 + min(15.0, sc),
                    )
                )

        items.sort(key=lambda x: x.priority, reverse=True)
        filtered = items if cat_filter == "ALL" else [it for it in items if it.category == cat_filter]
        return RadarAlertsResponse(
            timestamp=time.time(),
            mode=self.mode.value,
            symbols_scanned=len(self.watchlist),
            total_alerts=len(items),
            board_count=board_cnt,
            momentum_count=mom_cnt,
            flow_count=flow_cnt,
            items=filtered[: max(1, min(50, limit))],
        )

    async def start_kline_trainer_async(self, req: TrainerStartRequest) -> TrainerSessionResponse:
        """Start an isolated 同花顺-style Blind K-Line Training Session using real historical 1D bars (or fresh sim)."""
        cands: list[tuple[str, str, str, float, list[KlineBar]]] = []
        pool = (
            [normalize_symbol(req.symbol)]
            if req.symbol
            else [s for s in self.watchlist if not is_market_index_symbol(s, self.metas[s].name if s in self.metas else "")]
        )
        for sym in pool:
            if sym not in self.metas or sym not in self.sim_engines:
                continue
            meta = self.metas[sym]
            bars = list(self.sim_engines[sym].klines_1d)
            if len(bars) < (req.bars_visible + req.session_days + 2):
                try:
                    fetched = await self.feed.fetch_klines(sym, period="1d", count=160)
                    if len(fetched) > len(bars):
                        bars = fetched
                except Exception:
                    pass
            if len(bars) >= 30:
                cands.append((sym, meta.name, meta.board, meta.limit_pct, bars))
        return self.kline_trainer.start_session(req, cands)

    def trainer_action(self, req: TrainerActionRequest) -> TrainerSessionResponse:
        return self.kline_trainer.apply_action(req)

    def get_trainer_session(self, session_id: str) -> TrainerSessionResponse:
        return self.kline_trainer.get_session(session_id)

    def get_trainer_history(self):
        return self.kline_trainer.get_history()
