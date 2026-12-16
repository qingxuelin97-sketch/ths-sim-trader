from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    LIMIT = "LIMIT"                  # 普通限价单（可吃单，剩余挂单排队）
    ICEBERG = "ICEBERG"              # 冰山委托（隐藏真实总量，仅明盘露 display_qty）
    MARKET_IOC = "MARKET_IOC"        # 市价全档扫单即成剩撤
    BEST_5_IOC = "BEST_5_IOC"        # 五档即成剩撤（A股标准市价单）
    BEST_5_LIMIT = "BEST_5_LIMIT"    # 五档即成剩转限价（A股标准市价单）
    LIMIT_IOC = "LIMIT_IOC"          # 限价即成剩撤（不排队，不够卖/买量则剩余撤单）
    LIMIT_FOK = "LIMIT_FOK"          # 限价全成或撤（买/卖量不够则一笔不成交直接撤销）


class OrderStatus(str, Enum):
    PENDING_NET = "PENDING_NET"      # 网络在途（模拟真实撮合延迟）
    NEW = "NEW"
    OPEN = "OPEN"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class MarketMode(str, Enum):
    SIM = "SIM"
    LIVE = "LIVE"


class SessionPhase(str, Enum):
    OPEN_AUCTION_CANCEL = "OPEN_AUCTION_CANCEL"      # 09:15-09:20 开盘集合竞价（可撤单）
    OPEN_AUCTION_LOCKED = "OPEN_AUCTION_LOCKED"      # 09:20-09:25 开盘集合竞价（不可撤单）
    PRE_OPEN_WAIT = "PRE_OPEN_WAIT"                  # 09:25-09:30 开盘撮合完毕等待连续竞价
    CONTINUOUS_AM = "CONTINUOUS_AM"                  # 09:30-11:30 早盘连续竞价
    LUNCH_BREAK = "LUNCH_BREAK"                      # 11:30-13:00 午间休市
    CONTINUOUS_PM = "CONTINUOUS_PM"                  # 13:00-14:57 午盘连续竞价
    CLOSE_AUCTION_LOCKED = "CLOSE_AUCTION_LOCKED"    # 14:57-15:00 收盘集合竞价（不可撤单）
    AFTER_HOURS_FIXED = "AFTER_HOURS_FIXED"          # 15:05-15:30 科创板/创业板盘后定价交易
    CLOSED = "CLOSED"                                # 15:00-15:05 / 15:30+ 日终收盘


class LiquidityProfile(str, Enum):
    DEEP = "DEEP"          # 大盘蓝筹：盘口厚实
    NORMAL = "NORMAL"      # 标准中盘：正常流动性
    THIN = "THIN"          # 小盘稀薄：大单极易扫穿多档
    CRISIS = "CRISIS"      # 流动性枯竭：买卖极薄、价差大


class ScenarioType(str, Enum):
    NORMAL = "NORMAL"
    RALLY_LIMIT_UP = "RALLY_LIMIT_UP"       # 游资点火拉涨停封板
    CRASH_LIMIT_DOWN = "CRASH_LIMIT_DOWN"   # 核按钮砸跌停封死
    BREAK_LIMIT = "BREAK_LIMIT"             # 炸板/撬板剧烈博弈
    LIQUIDITY_SHOCK = "LIQUIDITY_SHOCK"     # 流动性瞬时枯竭


class FeeConfig(BaseModel):
    commission_rate: float = 0.00025     # 万分之2.5
    min_commission: float = 5.0          # 最低5元（设为0即免五）
    stamp_duty_rate: float = 0.0005      # 千分之0.5（仅卖出收取）
    transfer_fee_rate: float = 0.00001   # 十万分之1（双向收取）


class StockMeta(BaseModel):
    symbol: str          # e.g. sh600519
    code: str            # e.g. 600519
    name: str
    market: str          # SH / SZ / BJ
    board: str           # MAIN / CHINEXT / STAR / BSE / ST
    sector: str = "综合"
    limit_pct: float     # 0.10 / 0.20 / 0.30 / 0.05
    prev_close: float
    limit_up: float
    limit_down: float
    lot_size: int = 100
    base_liquidity_lots: int = 300
    float_cap_yi: float = 0.0
    daily_turnover_yi: float = 0.0
    concept_tags: list[str] = Field(default_factory=list)


class QueueOrderItem(BaseModel):
    """Single individual resting order inside a Level-2 price queue (千档/买卖一逐笔委托队列)."""
    lots: int
    shares: int
    is_user: bool = False
    is_iceberg: bool = False
    agent_type: str = "MM"


class CallAuctionTracePoint(BaseModel):
    time_str: str = ""               # HH:MM:SS
    ref_price: float = 0.0
    matched_lots: int = 0
    unmatched_lots: int = 0
    unmatched_side: Literal["BUY", "SELL", "NONE"] = "NONE"
    spoof_active: bool = False


class CallAuctionSnapshot(BaseModel):
    active: bool = False
    phase: SessionPhase = SessionPhase.CONTINUOUS_AM
    can_cancel: bool = True
    ref_price: float = 0.0            # 虚拟匹配价（开盘/收盘参考价）
    matched_volume_lots: int = 0      # 虚拟匹配量（手）
    unmatched_volume_lots: int = 0    # 虚拟未匹配量（手）
    unmatched_side: Literal["BUY", "SELL", "NONE"] = "NONE"
    indicative_change_pct: float = 0.0
    spoof_wall_active: bool = False
    spoof_pulled: bool = False
    spoof_wall_lots: int = 0
    spoof_wall_side: Literal["BUY", "SELL", "NONE"] = "NONE"
    auction_stage_label: str = ""
    commitment_ramp_mult: float = 1.0
    seconds_to_lock: int = 0          # 距 09:20 锁撤 或 09:25/15:00 撮合倒计时（秒）
    trace: list[CallAuctionTracePoint] = Field(default_factory=list)


class OrderBookLevel(BaseModel):
    price: float
    volume: int              # visible shares
    lots: int                # visible hands
    hidden_volume: int = 0   # iceberg reserve shares (not publicly visible on real exchange, shown only as indicator when triggered)
    order_count: int = 1
    my_volume: int = 0       # user/model resting shares at this level
    my_queue_ahead: int = 0  # shares ahead of user's earliest order at this level


class BoardSealTracePoint(BaseModel):
    time_str: str
    price: float
    seal_lots: int = 0
    seal_amount_yuan: float = 0.0
    delta_lots_per_min: float = 0.0
    board_state: str = "NONE"
    event_tag: str = ""


class OrderBookSnapshot(BaseModel):
    symbol: str
    mode: MarketMode
    timestamp: float
    sim_time_str: str = "09:30:00"
    session_phase: SessionPhase = SessionPhase.CONTINUOUS_AM
    can_cancel_now: bool = True
    last_price: float
    prev_close: float
    open_price: float
    high_price: float
    low_price: float
    avg_price: float
    change: float
    change_pct: float
    limit_up: float
    limit_down: float
    is_limit_up: bool = False
    is_limit_down: bool = False
    seal_amount_yuan: float = 0.0     # 涨停/跌停封单金额（元）
    seal_lots: int = 0                # 涨停/跌停封单手数
    buy_cage_max: float = 0.0         # 全面注册制 2% 买入价格笼子上限
    sell_cage_min: float = 0.0        # 全面注册制 2% 卖出价格笼子下限
    total_volume_shares: int = 0
    total_volume_lots: int = 0
    total_turnover: float = 0.0
    outer_lots: int = 0
    inner_lots: int = 0
    turnover_rate: float = 0.0
    volume_ratio: float = 1.0
    amplitude_pct: float = 0.0
    pe_ttm: float = 0.0
    pb: float = 0.0
    market_cap_yi: float = 0.0
    float_cap_yi: float = 0.0
    asks: list[OrderBookLevel] = Field(default_factory=list)
    bids: list[OrderBookLevel] = Field(default_factory=list)
    ask1_queue: list[QueueOrderItem] = Field(default_factory=list)  # Level-2 卖一逐笔委托队列
    bid1_queue: list[QueueOrderItem] = Field(default_factory=list)  # Level-2 买一逐笔委托队列
    call_auction: Optional[CallAuctionSnapshot] = None
    total_ask_volume: int = 0
    total_bid_volume: int = 0
    weibi_pct: float = 0.0
    weicha_lots: int = 0
    spread: float = 0.0
    spread_bps: float = 0.0
    market_status: str = "SIM_TRADING"
    liquidity_profile: LiquidityProfile = LiquidityProfile.NORMAL
    scenario: ScenarioType = ScenarioType.NORMAL
    # Finite-Float Scarcity & Multi-Agent Adversarial Telemetry
    ask_exhausted: bool = False
    bid_exhausted: bool = False
    ask_supply_pct: float = 100.0
    bid_supply_pct: float = 100.0
    market_regime: str = "多空博弈"
    last_game_event: str = ""
    # Real-Data Volume Cadence & Small/Mid-Cap Visibility / Retail Discovery Telemetry
    attention_score: float = 15.0
    visibility_stage: str = "UNNOTICED"
    visibility_label: str = "冷门潜伏"
    retail_entry_rate_mult: float = 1.0
    retail_fomo_sentiment: float = 0.0
    effective_trades_per_min: float = 10.0
    ths_hot_rank: Optional[int] = None
    # Chip-Coupled Overhead Supply & Limit-Up Seal Strength Telemetry
    overhead_chip_pressure: float = 0.0
    chip_support_strength: float = 0.0
    seal_to_turnover_pct: float = 0.0
    seal_to_float_pct: float = 0.0
    seal_strength_label: str = ""
    # Limit-Up Board State Machine & Sector/Concept Leader Contagion Telemetry
    board_state: str = "NONE"          # NONE / SEALED / BROKEN_BATTLE / RESEALED / BIG_NOODLE_DUMP
    broken_board_count: int = 0
    sector_contagion_boost: float = 0.0
    prev_day_board_outcome: str = "NORMAL"  # NORMAL / LIMIT_UP_SEALED / BROKEN_BOARD / LIMIT_DOWN
    # Margin Financing Crowding & Leveraged Unwind Telemetry
    margin_crowding_score: float = 0.0
    margin_crowding_label: str = "正常"
    # Limit-Up/Down FIFO Queue Fill-Probability Estimator & Live Seal-Depth Momentum Trace
    limit_queue_fill_prob_pct: Optional[float] = None
    limit_queue_advice: str = ""
    seal_delta_lots_per_min: float = 0.0
    seal_trace: list[BoardSealTracePoint] = Field(default_factory=list)


class TickTrade(BaseModel):
    seq: int
    symbol: str
    time_str: str
    timestamp: float
    price: float
    quantity: int
    lots: int
    side: Literal["B", "S", "N"]
    is_big: bool = False
    involves_user: bool = False
    user_side: Optional[Literal["BUY", "SELL"]] = None
    user_lots: int = 0
    event_tag: Optional[str] = None


class IntradayPoint(BaseModel):
    time_str: str
    price: float
    avg_price: float
    volume_lots: int
    turnover: float


class KlineBar(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float
    volume_lots: int
    turnover: float = 0.0
    event_tag: Optional[str] = None
    event_detail: Optional[str] = None


class FinancialPeriodItem(BaseModel):
    report_date: str
    report_name: str
    revenue: Optional[float] = None
    revenue_yoy_pct: Optional[float] = None
    revenue_qoq_pct: Optional[float] = None
    net_profit: Optional[float] = None
    net_profit_yoy_pct: Optional[float] = None
    net_profit_qoq_pct: Optional[float] = None
    deducted_net_profit: Optional[float] = None
    deducted_net_profit_yoy_pct: Optional[float] = None
    eps: Optional[float] = None
    bps: Optional[float] = None
    ocf_per_share: Optional[float] = None
    roe_pct: Optional[float] = None
    gross_margin_pct: Optional[float] = None
    net_margin_pct: Optional[float] = None
    debt_ratio_pct: Optional[float] = None
    current_ratio: Optional[float] = None
    quick_ratio: Optional[float] = None


class DividendRecord(BaseModel):
    report_date: str
    plan_profile: str
    record_date: str = ""
    ex_dividend_date: str = ""
    pretax_bonus_rmb: Optional[float] = None   # 每10股派现(税前, 元)
    bonus_share_ratio: Optional[float] = None  # 每10股送转(股)
    progress: str = ""


class BalanceCashflowSnapshot(BaseModel):
    report_date: str
    total_assets: Optional[float] = None
    total_liabilities: Optional[float] = None
    total_equity: Optional[float] = None
    monetary_funds: Optional[float] = None
    inventory: Optional[float] = None
    accounts_receivable: Optional[float] = None
    operating_cashflow: Optional[float] = None
    investing_cashflow: Optional[float] = None
    financing_cashflow: Optional[float] = None
    net_cash_change: Optional[float] = None


class BusinessSegmentItem(BaseModel):
    name: str
    revenue: Optional[float] = None
    ratio_pct: Optional[float] = None
    gross_margin_pct: Optional[float] = None


class CompanyProfile(BaseModel):
    org_name: str = ""
    industry: str = ""
    csrc_industry: str = ""
    security_type: str = ""
    province: str = ""
    chairman: str = ""
    listing_date: str = ""
    employees: Optional[int] = None
    profile: str = ""
    business_scope: str = ""


class FinancialHealthSummary(BaseModel):
    report_date: str = ""
    dupont_net_margin_pct: Optional[float] = None
    dupont_asset_turnover: Optional[float] = None
    dupont_equity_multiplier: Optional[float] = None
    dupont_roe_implied_pct: Optional[float] = None
    ocf_to_net_profit_ratio: Optional[float] = None
    cash_to_debt_ratio: Optional[float] = None
    quality_score: float = 0.0
    quality_grade: str = "中"
    highlights: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class CompanyFinancialsResponse(BaseModel):
    symbol: str
    code: str
    name: str
    source: str = "F10"
    updated_at: float = 0.0
    last_price: float = 0.0
    pe_ttm: float = 0.0
    pb: float = 0.0
    market_cap_yi: float = 0.0
    float_cap_yi: float = 0.0
    dividend_yield_ttm_pct: Optional[float] = None
    latest_report_name: str = ""
    profile: CompanyProfile = Field(default_factory=CompanyProfile)
    reports: list[FinancialPeriodItem] = Field(default_factory=list)
    single_quarter_reports: list[FinancialPeriodItem] = Field(default_factory=list)
    annual_reports: list[FinancialPeriodItem] = Field(default_factory=list)
    statements: list[BalanceCashflowSnapshot] = Field(default_factory=list)
    business_segments: list[BusinessSegmentItem] = Field(default_factory=list)
    dividends: list[DividendRecord] = Field(default_factory=list)
    health_summary: Optional[FinancialHealthSummary] = None


class LimitPoolStock(BaseModel):
    symbol: str
    code: str
    name: str
    price: float
    change_pct: float
    turnover_yi: float = 0.0
    turnover_rate_pct: float = 0.0
    limit_streak: int = 1
    first_seal_time: str = ""
    industry: str = ""


class MarketBreadthSnapshot(BaseModel):
    trade_date: str = ""
    limit_up_count: int = 0
    limit_down_count: int = 0
    max_streak: int = 0
    limit_up_pool: list[LimitPoolStock] = Field(default_factory=list)
    limit_down_pool: list[LimitPoolStock] = Field(default_factory=list)
    updated_at: float = 0.0
    source: str = "全市场涨跌停池"


class SimBreadthBucket(BaseModel):
    label: str
    count: int = 0
    tone: Literal["up", "flat", "down"] = "flat"


class AdlPoint(BaseModel):
    day: int
    label: str
    adl: int
    up_count: int
    down_count: int
    limit_up_count: int = 0


class SimMarketBreadthResponse(BaseModel):
    timestamp: float
    trading_day: int
    total_count: int = 0
    up_count: int = 0
    down_count: int = 0
    flat_count: int = 0
    up_ratio_pct: float = 50.0
    median_change_pct: float = 0.0
    limit_up_count: int = 0
    limit_down_count: int = 0
    broken_board_count: int = 0
    broken_board_rate_pct: float = 0.0
    total_turnover_yi: float = 0.0
    sentiment_score: float = 50.0
    sentiment_label: str = "震荡平衡"
    active_mainline_sector: str = ""
    mainline_phase_cn: str = ""
    mainline_leader_name: str = ""
    defensive_counter_sector: str = ""
    buckets: list[SimBreadthBucket] = Field(default_factory=list)
    adl_current: int = 0
    adl_history: list[AdlPoint] = Field(default_factory=list)
    summary: str = ""


class CapitalFlowDay(BaseModel):
    date: str
    main_net: float = 0.0
    super_large_net: float = 0.0
    large_net: float = 0.0
    medium_net: float = 0.0
    small_net: float = 0.0
    main_net_pct: float = 0.0
    super_large_pct: float = 0.0
    large_pct: float = 0.0
    medium_pct: float = 0.0
    small_pct: float = 0.0
    close_price: float = 0.0
    change_pct: float = 0.0


class CapitalFlowResponse(BaseModel):
    symbol: str
    code: str
    name: str
    source: str = "主力资金流向"
    updated_at: float = 0.0
    main_net_5d: float = 0.0
    latest: Optional[CapitalFlowDay] = None
    history: list[CapitalFlowDay] = Field(default_factory=list)


class MarginDayRecord(BaseModel):
    date: str
    rz_balance: float = 0.0
    rz_buy: float = 0.0
    rz_repay: float = 0.0
    rz_net: float = 0.0
    rq_balance: float = 0.0
    rq_volume: int = 0
    rzrq_balance: float = 0.0
    rz_float_ratio_pct: Optional[float] = None


class DragonTigerSeat(BaseModel):
    dept_name: str
    buy_amt: float = 0.0
    sell_amt: float = 0.0
    net_amt: float = 0.0
    is_institution: bool = False


class DragonTigerRecord(BaseModel):
    trade_date: str
    close_price: float = 0.0
    change_pct: float = 0.0
    explanation: str = ""
    net_amt: float = 0.0
    buy_amt: float = 0.0
    sell_amt: float = 0.0
    buy_seats: list[DragonTigerSeat] = Field(default_factory=list)
    sell_seats: list[DragonTigerSeat] = Field(default_factory=list)


class MarginAndLhbResponse(BaseModel):
    symbol: str
    code: str
    name: str
    updated_at: float = 0.0
    source: str = "东方财富两融与龙虎榜"
    margin_history: list[MarginDayRecord] = Field(default_factory=list)
    dragon_tiger: list[DragonTigerRecord] = Field(default_factory=list)


class SweepImpactPoint(BaseModel):
    notional_rmb: float
    fillable_rmb: float
    fill_ratio_pct: float
    avg_price: float
    worst_price: float
    slippage_bps: float
    levels_consumed: int
    exhausts_book: bool = False


class MicrostructureAnalyticsResponse(BaseModel):
    symbol: str
    name: str
    mode: str
    timestamp: float
    last_price: float
    mid_price: float
    microprice: float
    microprice_skew_bps: float
    spread_bps: float
    obi_l1: float
    obi_l5: float
    obi_l10: float
    bid_hhi: float
    ask_hhi: float
    ask5_rmb: float
    ask10_rmb: float
    bid5_rmb: float
    bid10_rmb: float
    cap_tier: str
    band_1pct_rmb: float
    vpin_toxicity: float
    aggressive_buy_ratio_pct: float
    realized_tick_vol_bps: float
    seal_to_float_pct: float
    market_regime: str
    cvd_divergence: str = "NEUTRAL"
    cvd_net_rmb: float = 0.0
    active_tactical_play: str = "NONE"
    buy_impact_curve: list[SweepImpactPoint] = Field(default_factory=list)
    sell_impact_curve: list[SweepImpactPoint] = Field(default_factory=list)


class TcaAttributionItem(BaseModel):
    key: str
    order_count: int
    filled_notional: float
    vwap_slippage_bps: float
    slippage_cost_rmb: float
    fees_rmb: float
    total_cost_bps: float


class AccountTcaResponse(BaseModel):
    timestamp: float
    total_orders: int
    filled_orders: int
    rejected_orders: int
    fill_rate_pct: float
    total_filled_notional: float
    maker_ratio_pct: float
    taker_ratio_pct: float
    auction_ratio_pct: float
    vwap_slippage_bps: float
    fee_drag_bps: float
    total_implementation_shortfall_bps: float
    total_slippage_cost_rmb: float
    total_fees_rmb: float
    price_improved_orders: int
    by_symbol: list[TcaAttributionItem] = Field(default_factory=list)
    by_source: list[TcaAttributionItem] = Field(default_factory=list)


class BacktestRequest(BaseModel):
    symbol: str
    strategy: Literal[
        "MA_CROSS",
        "MACD_CROSS",
        "KDJ_OVERSOLD",
        "BOLL_MEANREV",
        "RSI_MEANREV",
        "VOLUME_BREAKOUT",
    ] = "MA_CROSS"
    initial_cash: float = Field(default=1_000_000.0, ge=10_000.0, le=100_000_000.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=50.0)
    period: Literal["1d", "60m", "30m"] = "1d"
    params: dict[str, float] = Field(default_factory=dict, description="可选策略超参，如 fast/slow/lookback/vol_mult/rsi_period")
    stop_loss_pct: Optional[float] = Field(default=None, gt=0.0, le=50.0, description="可选硬止损百分比(%)，严格遵守 T+1 与一字跌停约束")
    take_profit_pct: Optional[float] = Field(default=None, gt=0.0, le=300.0, description="可选止盈百分比(%)")
    volume_impact_enabled: bool = Field(default=False, description="启用 Almgren-Chriss 量能占比平方根冲击滑点（真实反映大资金在小盘股中的冲击成本与成交量容量限制）")
    impact_coeff_bps: float = Field(default=120.0, ge=0.0, le=500.0, description="平方根冲击滑点系数（bps * sqrt(POV)）")
    max_bar_participation_pct: float = Field(default=15.0, ge=1.0, le=100.0, description="单根 K 线最大允许成交量参与率上限(%)")


class BacktestPoint(BaseModel):
    date: str
    close: float
    strategy_equity: float
    benchmark_equity: float
    signal: Optional[Literal["BUY", "SELL"]] = None


class BacktestTrade(BaseModel):
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    quantity: int
    pnl: float
    pnl_pct: float
    holding_bars: int
    reason: str


class BacktestResponse(BaseModel):
    symbol: str
    name: str
    strategy: str
    strategy_name: str
    period: str
    bars_count: int
    start_date: str
    end_date: str
    initial_cash: float
    final_equity: float
    total_return_pct: float
    benchmark_return_pct: float
    alpha_pct: float
    annualized_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    profit_factor: float = 0.0
    avg_holding_bars: float = 0.0
    win_rate_pct: float
    total_trades: int
    total_fees_paid: float
    avg_impact_slippage_bps: float = 0.0
    total_impact_cost_rmb: float = 0.0
    max_bar_participation_pct_seen: float = 0.0
    params_used: dict[str, float] = Field(default_factory=dict)
    curve: list[BacktestPoint] = Field(default_factory=list)
    trades: list[BacktestTrade] = Field(default_factory=list)


class BacktestOptimizeRequest(BaseModel):
    symbol: str
    strategy: Literal[
        "MA_CROSS",
        "MACD_CROSS",
        "KDJ_OVERSOLD",
        "BOLL_MEANREV",
        "RSI_MEANREV",
        "VOLUME_BREAKOUT",
    ] = "MA_CROSS"
    period: Literal["1d", "60m", "30m"] = "1d"
    initial_cash: float = Field(default=1_000_000.0, ge=10_000.0, le=100_000_000.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=50.0)
    param_grid: dict[str, list[float]] = Field(
        default_factory=dict,
        description="参数网格字典，留空自动使用该策略默认网格（最多运行64组组合）",
    )
    metric: Literal["sharpe_ratio", "total_return_pct", "calmar_ratio", "sortino_ratio", "alpha_pct"] = "sharpe_ratio"
    top_n: int = Field(default=8, ge=1, le=30)


class BacktestOptimizeCandidate(BaseModel):
    rank: int
    params: dict[str, float]
    score: float
    total_return_pct: float
    alpha_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    max_drawdown_pct: float
    win_rate_pct: float
    total_trades: int


class BacktestOptimizeResponse(BaseModel):
    symbol: str
    name: str
    strategy: str
    period: str
    metric: str
    combinations_tested: int
    best_params: dict[str, float] = Field(default_factory=dict)
    best_score: float = 0.0
    candidates: list[BacktestOptimizeCandidate] = Field(default_factory=list)


class PortfolioBacktestRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=2, max_length=15)
    weights: Optional[list[float]] = Field(default=None, description="可选各标的权重（留空默认等权）")
    strategy: Literal[
        "MA_CROSS",
        "MACD_CROSS",
        "KDJ_OVERSOLD",
        "BOLL_MEANREV",
        "RSI_MEANREV",
        "VOLUME_BREAKOUT",
    ] = "MA_CROSS"
    period: Literal["1d", "60m", "30m"] = "1d"
    initial_cash: float = Field(default=1_000_000.0, ge=100_000.0, le=100_000_000.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=50.0)
    params: dict[str, float] = Field(default_factory=dict)
    stop_loss_pct: Optional[float] = Field(default=None, gt=0.0, le=50.0)
    take_profit_pct: Optional[float] = Field(default=None, gt=0.0, le=300.0)
    volume_impact_enabled: bool = Field(default=False, description="对组合各子仓启用 Almgren-Chriss √POV 流动性冲击成本")
    max_bar_participation_pct: float = Field(default=15.0, ge=1.0, le=100.0, description="单根 K 线最大成交量参与率上限(%)")


class PortfolioSleeveSummary(BaseModel):
    symbol: str
    name: str
    weight_pct: float
    allocated_cash: float
    final_equity: float
    total_return_pct: float
    benchmark_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    total_trades: int
    total_fees_paid: float


class PortfolioBacktestResponse(BaseModel):
    strategy: str
    strategy_name: str
    period: str
    aligned_bars: int
    start_date: str
    end_date: str
    initial_cash: float
    final_equity: float
    total_return_pct: float
    benchmark_return_pct: float
    alpha_pct: float
    annualized_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    total_fees_paid: float
    total_impact_cost_rmb: float = 0.0
    sleeves: list[PortfolioSleeveSummary] = Field(default_factory=list)
    correlation_matrix: dict[str, dict[str, float]] = Field(default_factory=dict)
    curve: list[BacktestPoint] = Field(default_factory=list)


class FillRecord(BaseModel):
    fill_id: str
    order_id: str
    symbol: str
    name: str
    side: Side
    price: float
    quantity: int
    lots: int
    amount: float
    commission: float
    stamp_duty: float
    transfer_fee: float
    total_fee: float
    timestamp: float
    time_str: str
    sim_date: str = ""
    sim_time: str = ""
    role: Literal["TAKER", "MAKER", "AUCTION"]
    source: str = "HUMAN"


class OrderRecord(BaseModel):
    order_id: str
    symbol: str
    name: str
    side: Side
    order_type: OrderType
    price: float
    quantity: int
    display_quantity: Optional[int] = None   # 冰山单明盘显露股数
    filled_quantity: int = 0
    remaining_quantity: int = 0
    avg_fill_price: float = 0.0
    status: OrderStatus = OrderStatus.NEW
    created_at: float
    updated_at: float
    time_str: str
    source: str = "HUMAN"
    reason: str = ""
    reject_reason: str = ""
    liquidity_note: str = ""
    queue_ahead: int = 0
    initial_queue_ahead: int = 0
    frozen_cash: float = 0.0
    total_commission: float = 0.0
    total_stamp_duty: float = 0.0
    total_transfer_fee: float = 0.0
    benchmark_price: float = 0.0
    slippage_bps: float = 0.0
    slippage_cost: float = 0.0
    latency_ms: int = 0
    fills: list[FillRecord] = Field(default_factory=list)


class PositionItem(BaseModel):
    symbol: str
    name: str
    total_qty: int
    available_qty: int
    today_bought_qty: int
    frozen_sell_qty: int
    avg_cost: float
    last_price: float
    market_value: float
    unrealized_pnl: float
    unrealized_pnl_pct: float
    realized_pnl: float


class CashFlowItem(BaseModel):
    id: str
    time_str: str
    timestamp: float
    symbol: str
    action: str
    amount: float
    fee: float
    balance_after: float
    note: str


class EquityCurvePoint(BaseModel):
    time_str: str
    equity: float
    pnl_pct: float = 0.0


class LiveNewsItem(BaseModel):
    id: str
    time_str: str
    title: str
    summary: str
    important: bool = False
    source: str = "7x24快讯"
    symbols: list[str] = Field(default_factory=list)


class CreateConditionalOrderRequest(BaseModel):
    symbol: str
    side: Side
    trigger_op: Literal["GTE", "LTE"] = "GTE"
    trigger_price: float = Field(..., gt=0)
    order_type: OrderType = OrderType.BEST_5_IOC
    limit_price: Optional[float] = Field(default=None, gt=0)
    quantity: int = Field(..., gt=0)
    source: str = "HUMAN"
    note: str = ""


class CreateTwapRequest(BaseModel):
    symbol: str
    side: Side
    total_quantity: int = Field(..., gt=0)
    slices: int = Field(default=5, ge=2, le=50)
    interval_sec: float = Field(default=3.0, ge=0.5, le=120.0)
    order_type: OrderType = OrderType.BEST_5_IOC
    limit_price: Optional[float] = Field(default=None, gt=0)
    source: str = "HUMAN"
    note: str = ""


class CreateOcoOrderRequest(BaseModel):
    symbol: str
    quantity: int = Field(..., gt=0)
    take_profit_price: float = Field(..., gt=0, description="止盈触发价（现价 >= 此价触发卖出）")
    stop_loss_price: float = Field(..., gt=0, description="止损触发价（现价 <= 此价触发卖出）")
    order_type: OrderType = OrderType.BEST_5_IOC
    source: str = "HUMAN"
    note: str = ""


class CreatePovRequest(BaseModel):
    symbol: str
    side: Side
    total_quantity: int = Field(..., gt=0)
    participation_rate_pct: float = Field(default=15.0, ge=2.0, le=50.0, description="跟量占比(%)，按市场新增成交量的固定比例拆单")
    max_slice_lots: int = Field(default=50, ge=1, le=500, description="单笔子单最大手数上限")
    order_type: OrderType = OrderType.BEST_5_IOC
    limit_price: Optional[float] = Field(default=None, gt=0)
    source: str = "HUMAN"
    note: str = ""


class CreateTrailingStopRequest(BaseModel):
    symbol: str
    side: Side = Side.SELL
    quantity: int = Field(..., gt=0)
    trail_pct: float = Field(default=2.0, ge=0.2, le=20.0, description="移动追踪回撤/反弹百分比(%)")
    activation_price: Optional[float] = Field(default=None, gt=0, description="可选激活价：到达此价后才开始追踪高/低点")
    order_type: OrderType = OrderType.BEST_5_IOC
    source: str = "HUMAN"
    note: str = ""


class CreateVwapRequest(BaseModel):
    symbol: str
    side: Side
    total_quantity: int = Field(..., gt=0)
    slices: int = Field(default=6, ge=2, le=40)
    interval_sec: float = Field(default=3.0, ge=0.5, le=120.0)
    profile: Literal["ASHARE_U", "FRONT_LOADED", "BACK_LOADED"] = "ASHARE_U"
    order_type: OrderType = OrderType.BEST_5_IOC
    limit_price: Optional[float] = Field(default=None, gt=0)
    source: str = "HUMAN"
    note: str = ""


class CreateSniperRequest(BaseModel):
    symbol: str
    side: Side
    total_quantity: int = Field(..., gt=0)
    limit_price: float = Field(..., gt=0, description="狙击限价：买单仅在卖盘<=此价出现流动时隐身狙击，卖单仅在买盘>=此价狙击")
    max_slice_lots: int = Field(default=30, ge=1, le=500, description="单次狙击最大手数上限")
    min_sweep_lots: int = Field(default=1, ge=1, le=200, description="对手盘达标价位最小可吃手数阈值")
    timeout_sec: float = Field(default=300.0, ge=5.0, le=7200.0, description="狙击任务超时自动结束秒数")
    source: str = "HUMAN"
    note: str = ""


class CreateGridRequest(BaseModel):
    symbol: str
    lower_price: float = Field(..., gt=0, description="网格下沿价")
    upper_price: float = Field(..., gt=0, description="网格上沿价（必须大于下沿价）")
    grid_levels: int = Field(default=6, ge=3, le=30, description="网格格数（含上下沿）")
    shares_per_grid: int = Field(default=200, gt=0, description="每触发一格的买卖股数（须符合板规整手）")
    max_total_trades: int = Field(default=20, ge=1, le=200, description="最大累计网格触发次数上限")
    order_type: OrderType = OrderType.BEST_5_IOC
    source: str = "HUMAN"
    note: str = ""


class CreatePairsAlgoRequest(BaseModel):
    symbol_a: str
    symbol_b: str
    trigger_ratio_op: Literal["LTE", "GTE"] = Field(..., description="价差比 price_a/price_b 触发方向")
    trigger_ratio: float = Field(..., gt=0, description="触发阈值 price_a / price_b")
    action_on_trigger: Literal["BUY_A_SELL_B", "SELL_A_BUY_B", "BUY_A_ONLY", "BUY_B_ONLY"] = "BUY_A_SELL_B"
    qty_a: int = Field(default=0, ge=0, description="标的 A 下单股数")
    qty_b: int = Field(default=0, ge=0, description="标的 B 下单股数")
    order_type: OrderType = OrderType.BEST_5_IOC
    source: str = "HUMAN"
    note: str = ""


class CreateBoardSniperRequest(BaseModel):
    symbol: str
    mode: Literal["SWEEP_BOARD", "RESEAL_SNIPER"] = Field(
        default="SWEEP_BOARD",
        description="SWEEP_BOARD=涨停前夕卖盘缩量一键扫板；RESEAL_SNIPER=炸板分歧后弱转强二次回封打板",
    )
    quantity: int = Field(..., ge=100)
    trigger_pct_of_limit: float = Field(default=98.8, ge=90.0, le=100.0, description="现价达涨停价该百分比时进入扫板触发区间")
    max_ask_lots_to_fire: int = Field(default=800, ge=10, le=500_000, description="卖一余量低于该手数时立刻按涨停价扫板")
    min_attention_score: float = Field(default=0.0, ge=0.0, le=100.0, description="可选最低市场曝光热度门槛")
    cancel_if_weak_seal_pct: Optional[float] = Field(default=None, ge=1.0, le=50.0, description="可选排板弱封撤单保护阈值（封成比%）")
    source: str = "HUMAN"
    note: str = ""


class ReplaceOrderRequest(BaseModel):
    new_price: float = Field(..., gt=0)
    new_quantity: Optional[int] = Field(default=None, gt=0)
    source: str = "HUMAN"


class AlgoTaskRecord(BaseModel):
    task_id: str
    kind: Literal["CONDITIONAL", "TWAP", "POV", "VWAP", "TRAILING_STOP", "SNIPER", "GRID", "PAIRS_TRIGGER", "BOARD_SNIPER"]
    symbol: str
    name: str
    side: Side
    status: Literal["ACTIVE", "COMPLETED", "CANCELLED", "FAILED"] = "ACTIVE"
    trigger_op: Optional[Literal["GTE", "LTE"]] = None
    trigger_price: Optional[float] = None
    oco_group_id: Optional[str] = None
    participation_rate_pct: Optional[float] = None
    last_market_vol_shares: int = 0
    max_slice_lots: int = 50
    min_sweep_lots: int = 1
    expires_at: Optional[float] = None
    trail_pct: Optional[float] = None
    activation_price: Optional[float] = None
    activated: bool = True
    extreme_price: Optional[float] = None
    vwap_profile: Optional[str] = None
    vwap_weights: list[float] = Field(default_factory=list)
    # Grid trading state
    grid_lower: Optional[float] = None
    grid_upper: Optional[float] = None
    grid_step: Optional[float] = None
    grid_anchor_price: Optional[float] = None
    shares_per_grid: int = 0
    # Pairs spread trigger state
    pair_symbol_b: Optional[str] = None
    pair_action: Optional[str] = None
    pair_qty_a: int = 0
    pair_qty_b: int = 0
    # Board Sniper (扫板/回封打板机) state
    board_sniper_mode: Optional[str] = None
    board_trigger_pct: float = 98.8
    board_max_ask_lots: int = 800
    board_min_attention: float = 0.0
    board_weak_seal_pct: Optional[float] = None
    order_type: OrderType = OrderType.BEST_5_IOC
    limit_price: Optional[float] = None
    total_quantity: int
    executed_quantity: int = 0
    slices_total: int = 1
    slices_done: int = 0
    interval_sec: float = 0.0
    next_run_at: float = 0.0
    created_at: float
    time_str: str
    source: str = "HUMAN"
    note: str = ""
    last_message: str = ""
    child_order_ids: list[str] = Field(default_factory=list)


class AccountSnapshot(BaseModel):
    initial_cash: float
    available_cash: float
    frozen_cash: float
    market_value: float
    total_equity: float
    total_pnl: float
    total_pnl_pct: float
    day_pnl: float
    day_pnl_pct: float
    realized_pnl: float = 0.0
    win_rate_pct: float = 0.0
    closed_trades: int = 0
    max_drawdown_pct: float = 0.0
    profit_factor: float = 0.0
    total_fees_paid: float
    total_slippage_cost: float
    trade_count: int
    trading_day: int
    t_plus_1_enabled: bool = True
    margin_enabled: bool = False
    max_leverage: float = 2.0
    margin_buying_power: float = 0.0
    margin_debt: float = 0.0
    fee_config: FeeConfig
    positions: list[PositionItem] = Field(default_factory=list)
    equity_curve: list[EquityCurvePoint] = Field(default_factory=list)


class OrderPreviewResponse(BaseModel):
    symbol: str
    side: Side
    order_type: OrderType
    requested_qty: int
    price: float
    can_submit: bool
    reject_reason: str = ""
    immediate_fill_qty: int = 0
    unfilled_qty: int = 0
    resting_qty: int = 0
    cancelled_qty: int = 0
    est_avg_fill_price: float = 0.0
    est_worst_fill_price: float = 0.0
    est_slippage_bps: float = 0.0
    est_amount: float = 0.0
    est_fee: float = 0.0
    est_queue_ahead: int = 0
    available_opposing_qty: int = 0
    liquidity_warning: str = ""
    level_breakdown: list[dict[str, Any]] = Field(default_factory=list)
    surveillance_risk_level: Literal["SAFE", "CAUTION", "HIGH", "BLOCKED"] = "SAFE"
    surveillance_warning: str = ""
    recommend_algo: bool = False


class PlaceOrderRequest(BaseModel):
    symbol: str
    side: Side
    order_type: OrderType = OrderType.LIMIT
    price: Optional[float] = None
    quantity: int = Field(..., gt=0, description="股数（主板/创业板买入须100整数倍，科创板>=200股可1股递增）")
    display_quantity: Optional[int] = Field(default=None, gt=0, description="冰山单明盘显露股数，留空默认总量的20%")
    use_margin: bool = Field(default=False, description="是否启用融资买入（需先开启两融模式，支持最高2倍杠杆）")
    client_order_id: Optional[str] = Field(default=None, description="幂等防重单号（相同 client_order_id 重复提交返回原委托）")
    stp_mode: Optional[Literal["REJECT_NEW", "CANCEL_RESTING", "DECREMENT_AND_CANCEL"]] = Field(
        default=None,
        description="自成交防范(STP)策略：REJECT_NEW(拒新单)/CANCEL_RESTING(自动撤旧挂单)/DECREMENT_AND_CANCEL(双边等量核减)",
    )
    source: str = Field(default="HUMAN", description="来源标识，如 HUMAN 或 MODEL:gemini-trader")
    reason: str = Field(default="", description="交易理由/模型思考摘要")


class MarginConfigRequest(BaseModel):
    enabled: bool = True
    max_leverage: float = Field(default=2.0, ge=1.1, le=3.0)
    annual_rate_pct: float = Field(default=8.35, ge=2.0, le=18.0)


class MarginRepayRequest(BaseModel):
    amount: float = Field(..., gt=0)


class MarginStatusResponse(BaseModel):
    margin_enabled: bool
    max_leverage: float
    annual_rate_pct: float
    total_assets: float
    cash_balance: float
    market_value: float
    margin_debt: float
    accrued_interest: float
    short_market_value: float = 0.0
    short_proceeds_frozen: float = 0.0
    short_annual_rate_pct: float = 10.35
    total_liability: float
    net_equity: float
    maintenance_ratio_pct: Optional[float] = None
    margin_buying_power: float
    risk_status: Literal["SAFE", "WARNING_140", "LIQUIDATION_130"] = "SAFE"


class ShortPositionItem(BaseModel):
    symbol: str
    name: str
    short_qty: int
    avg_short_price: float
    last_price: float
    short_market_value: float
    frozen_proceeds_rmb: float
    unrealized_pnl: float
    unrealized_pnl_pct: float
    realized_pnl: float = 0.0


class ShortSellRequest(BaseModel):
    symbol: str
    quantity: int = Field(..., gt=0, description="融券卖出股数（须符合板规整手）")
    order_type: OrderType = OrderType.BEST_5_IOC
    price: Optional[float] = Field(default=None, gt=0, description="限价单报单价（遵守 A 股融券卖出提价规则 >= 最新成交价）")
    uptick_guard: bool = Field(default=True, description="是否启用 A 股交易所融券卖出提价规则校验")
    source: str = "HUMAN"
    reason: str = ""


class BuyToCoverRequest(BaseModel):
    symbol: str
    quantity: int = Field(..., gt=0, description="买券还券股数（不可超过当前融券负债股数）")
    order_type: OrderType = OrderType.BEST_5_IOC
    price: Optional[float] = Field(default=None, gt=0)
    source: str = "HUMAN"
    reason: str = ""


class ShortActionResponse(BaseModel):
    action: Literal["SHORT_SELL", "BUY_TO_COVER"]
    symbol: str
    name: str
    requested_qty: int
    filled_qty: int
    avg_fill_price: float
    gross_amount_rmb: float
    total_fee_rmb: float
    frozen_proceeds_delta_rmb: float
    realized_pnl_rmb: float = 0.0
    remaining_short_qty: int
    margin_status: MarginStatusResponse
    message: str


class ShortBookResponse(BaseModel):
    margin_enabled: bool
    short_annual_rate_pct: float
    total_short_market_value: float
    total_frozen_proceeds_rmb: float
    total_unrealized_short_pnl: float
    positions: list[ShortPositionItem] = Field(default_factory=list)


class CorporateActionRequest(BaseModel):
    symbol: str
    cash_per_10_shares: float = Field(default=0.0, ge=0.0, description="每10股派现(税前, 元)")
    bonus_per_10_shares: float = Field(default=0.0, ge=0.0, description="每10股送转(股)")
    holding_period: Literal["UNDER_1M", "1M_TO_1Y", "OVER_1Y"] = Field(
        default="1M_TO_1Y",
        description="A股股息红利税分档：1个月内20%、1个月至1年10%、超1年免税",
    )


class CorporateActionResponse(BaseModel):
    symbol: str
    name: str
    held_shares_before: int
    held_shares_after: int
    gross_dividend_rmb: float
    dividend_tax_rmb: float
    net_dividend_rmb: float
    bonus_shares_added: int
    avg_cost_before: float
    avg_cost_after: float
    pre_ex_price: float = 0.0
    ex_ref_price: float = 0.0
    adj_factor: float = 1.0
    note: str


class CorporateActionPreviewResponse(BaseModel):
    symbol: str
    name: str
    has_position: bool
    preview_shares: int
    held_shares_after: int
    pre_ex_price: float
    ex_ref_price: float
    ex_gap_pct: float
    new_limit_up: float
    new_limit_down: float
    adj_factor: float
    tax_rate_pct: float
    dividend_yield_pct: float
    gross_dividend_rmb: float
    dividend_tax_rmb: float
    net_dividend_rmb: float
    bonus_shares_added: int
    avg_cost_before: float
    avg_cost_after: float
    note: str


class ModelLogItem(BaseModel):
    id: str
    timestamp: float
    time_str: str
    source: str
    action: str
    symbol: str
    detail: str
    status: str
    requested_qty: int = 0
    filled_qty: int = 0
    slippage_bps: float = 0.0


class SimControlRequest(BaseModel):
    mode: Optional[MarketMode] = None
    paused: Optional[bool] = None
    speed: Optional[float] = Field(default=None, ge=0.25, le=20.0)
    liquidity_profile: Optional[LiquidityProfile] = None
    scenario: Optional[ScenarioType] = None
    symbol: Optional[str] = None
    step_ticks: Optional[int] = Field(default=None, ge=1, le=200)
    allow_live_after_hours: Optional[bool] = None
    t_plus_1_enabled: Optional[bool] = None
    price_cage_enabled: Optional[bool] = None
    risk_enabled: Optional[bool] = None
    max_single_position_pct: Optional[float] = Field(default=None, ge=5.0, le=100.0)
    max_daily_loss_pct: Optional[float] = Field(default=None, ge=0.5, le=50.0)
    latency_ms: Optional[int] = Field(default=None, ge=0, le=2000)
    default_stp_mode: Optional[Literal["REJECT_NEW", "CANCEL_RESTING", "DECREMENT_AND_CANCEL"]] = None
    jump_session: Optional[Literal["OPEN_AUCTION", "OPEN_AUCTION_PRE_LOCK", "OPEN_AUCTION_LOCKED", "MORNING", "AFTERNOON", "CLOSE_AUCTION", "AFTER_HOURS"]] = None
    clone_live_to_sim: Optional[bool] = None


class ResetAccountRequest(BaseModel):
    initial_cash: float = Field(default=1_000_000.0, ge=10_000.0, le=1_000_000_000.0)
    min_commission: Optional[float] = None
    commission_rate: Optional[float] = None


class ArenaBotStatus(BaseModel):
    bot_id: str
    name: str
    style_tag: str
    description: str
    is_human: bool = False
    enabled: bool = False
    total_equity: float = 1_000_000.0
    available_cash: float = 1_000_000.0
    total_pnl: float = 0.0
    total_pnl_pct: float = 0.0
    realized_pnl: float = 0.0
    win_rate_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    trade_count: int = 0
    avg_slippage_bps: float = 0.0
    total_fees_paid: float = 0.0
    holdings_summary: str = "空仓"
    last_signal: str = "待机中"
    last_action_time: str = ""
    aggressiveness: float = 1.0
    max_position_pct: float = 35.0
    focus_symbol: Optional[str] = None


class ArenaStatusResponse(BaseModel):
    any_enabled: bool = False
    bots: list[ArenaBotStatus] = Field(default_factory=list)


class ArenaToggleRequest(BaseModel):
    bot_id: str = Field(default="all", description="lob_mm / hotmoney_mom / value_meanrev / all")
    enabled: bool
    symbol: Optional[str] = None


class ArenaBotConfigRequest(BaseModel):
    bot_id: str = Field(..., description="Strategy bot id (e.g. lob_mm / hotmoney_mom / value_meanrev / microprice_mm / hot_board_relay / mainforce_shadow)")
    aggressiveness: Optional[float] = Field(default=None, ge=0.3, le=2.5, description="下单激进度与频率倍率 (0.3x–2.5x)")
    max_position_pct: Optional[float] = Field(default=None, ge=10.0, le=95.0, description="单标的最大仓位上限 (%)")
    focus_symbol: Optional[str] = Field(default=None, description="锁定目标标的（传空字符串解除锁定）")


class SectorFlowItem(BaseModel):
    category: str
    name: str
    board_type: Literal["INDUSTRY", "CONCEPT"] = "INDUSTRY"
    avg_price: float = 0.0
    change_pct: float = 0.0
    turnover_pct: float = 0.0
    inflow_rmb: float = 0.0
    outflow_rmb: float = 0.0
    net_flow_rmb: float = 0.0
    net_ratio_pct: float = 0.0
    lead_symbol: str = ""
    lead_name: str = ""
    lead_price: float = 0.0
    lead_change_pct: float = 0.0


class SectorFlowsResponse(BaseModel):
    updated_at: float
    board_type: Literal["INDUSTRY", "CONCEPT"] = "INDUSTRY"
    source: str = "新浪行业资金流"
    top_inflows: list[SectorFlowItem] = Field(default_factory=list)
    top_outflows: list[SectorFlowItem] = Field(default_factory=list)
    total_net_flow_rmb: float = 0.0


class ScreenerRequest(BaseModel):
    symbols: Optional[list[str]] = None
    min_change_pct: Optional[float] = None
    max_change_pct: Optional[float] = None
    min_obi_l5: Optional[float] = None
    max_obi_l5: Optional[float] = None
    min_turnover_rate: Optional[float] = None
    max_turnover_rate: Optional[float] = None
    min_pe_ttm: Optional[float] = None
    max_pe_ttm: Optional[float] = None
    min_market_cap_yi: Optional[float] = None
    max_market_cap_yi: Optional[float] = None
    min_volume_ratio: Optional[float] = None
    max_spread_bps: Optional[float] = None
    cap_tiers: Optional[list[str]] = None
    sectors: Optional[list[str]] = None
    only_limit_up: bool = False
    only_limit_down: bool = False
    sort_by: Literal[
        "change_pct",
        "obi_l5",
        "turnover_rate",
        "turnover_amount",
        "market_cap_yi",
        "pe_ttm",
        "volume_ratio",
        "vpin_score",
        "band_1pct_rmb",
    ] = "change_pct"
    descending: bool = True
    limit: int = Field(default=50, ge=1, le=200)


class ScreenerHit(BaseModel):
    symbol: str
    code: str
    name: str
    sector: str
    board: str
    cap_tier: str
    last_price: float
    change_pct: float
    turnover_rate: float
    turnover_amount: float
    volume_ratio: float
    pe_ttm: float
    pb: float
    market_cap_yi: float
    float_cap_yi: float
    obi_l5: float
    spread_bps: float
    vpin_score: float
    band_1pct_rmb: float
    ask_top5_rmb: float
    bid_top5_rmb: float
    is_limit_up: bool
    is_limit_down: bool


class ScreenerResponse(BaseModel):
    universe_size: int
    matched_count: int
    hits: list[ScreenerHit] = Field(default_factory=list)


class BasketOrderLeg(BaseModel):
    symbol: str
    side: Side
    quantity: Optional[int] = Field(default=None, gt=0, description="精确股数（与 target_notional_rmb 二选一）")
    target_notional_rmb: Optional[float] = Field(
        default=None,
        gt=0,
        description="按目标金额自动折算 A 股整手股数（主板/创业板向下取100股，科创板>=200股）",
    )
    order_type: OrderType = OrderType.BEST_5_IOC
    price: Optional[float] = Field(default=None, gt=0)
    use_margin: bool = False


class BasketOrderRequest(BaseModel):
    legs: list[BasketOrderLeg] = Field(..., min_length=1, max_length=30)
    source: str = "BASKET"
    reason: str = ""
    dry_run: bool = Field(default=False, description="True 仅做全篮子预演与滑点测算，不实际下单")
    atomic_precheck: bool = Field(default=False, description="True 时若任一腿预检失败则整篮拒单")
    client_basket_id: Optional[str] = Field(default=None, description="幂等篮子 ID")


class BasketLegResult(BaseModel):
    symbol: str
    side: Side
    resolved_quantity: int = 0
    status: Literal["PREVIEW_OK", "PREVIEW_REJECTED", "SUBMITTED", "REJECTED", "SKIPPED"]
    order_id: Optional[str] = None
    filled_qty: int = 0
    avg_fill_price: float = 0.0
    est_or_actual_amount: float = 0.0
    est_or_actual_slippage_bps: float = 0.0
    message: str = ""


class BasketOrderResponse(BaseModel):
    basket_id: str
    dry_run: bool
    total_legs: int
    accepted_legs: int
    rejected_legs: int
    total_notional_rmb: float
    weighted_slippage_bps: float
    results: list[BasketLegResult] = Field(default_factory=list)


class WebhookCreateRequest(BaseModel):
    url: str = Field(..., min_length=8, description="接收事件推送的 HTTP/HTTPS 回调地址")
    events: list[str] = Field(
        default_factory=lambda: ["*"],
        description="订阅事件类型列表，如 ORDER_FILLED / ORDER_REJECTED / ALGO_TRIGGERED / RISK_BREACH / STP_TRIGGERED / MARGIN_WARNING / *",
    )
    secret: Optional[str] = Field(default=None, description="可选 HMAC-SHA256 签名密钥（附带于 X-THS-Signature 请求头）")
    enabled: bool = True
    note: str = ""


class WebhookRecord(BaseModel):
    webhook_id: str
    url: str
    events: list[str]
    enabled: bool = True
    has_secret: bool = False
    created_at: float
    note: str = ""
    deliveries_ok: int = 0
    deliveries_failed: int = 0


class WebhookDeliveryRecord(BaseModel):
    delivery_id: str
    webhook_id: str
    event_id: str
    event_type: str
    url: str
    status_code: int
    success: bool
    latency_ms: float
    timestamp: float
    error: str = ""


class AuditEventRecord(BaseModel):
    event_id: str
    timestamp: float
    time_str: str
    event_type: str
    severity: Literal["INFO", "WARN", "CRITICAL"] = "INFO"
    symbol: str = ""
    source: str = "SYSTEM"
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)


class SystemMetricsResponse(BaseModel):
    uptime_sec: float
    mode: str
    active_symbol: str
    watchlist_count: int
    ws_subscribers: int
    default_stp_mode: str
    sim_ticks_processed: int
    orders_total: int
    orders_filled: int
    orders_rejected: int
    fills_total: int
    stp_events_count: int
    active_algo_tasks: int
    arena_enabled: bool
    webhooks_registered: int
    webhook_deliveries_ok: int
    webhook_deliveries_failed: int
    audit_events_buffered: int
    cache_entries: dict[str, int] = Field(default_factory=dict)


class RecordingStartRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="录制标的列表，留空默认录制当前活跃标的")
    max_frames: int = Field(default=2000, ge=10, le=20000)
    note: str = ""
    source_mode: Literal["AUTO", "SIM", "LIVE"] = Field(
        default="AUTO",
        description="录制数据源：AUTO 跟随当前模式，LIVE 强制直录实盘五档与逐笔流（可在仿真模式下同步录制实盘用于后续回放撮合！）",
    )


class RecordingStatusResponse(BaseModel):
    active: bool = False
    session_id: Optional[str] = None
    symbols: list[str] = Field(default_factory=list)
    frame_count: int = 0
    max_frames: int = 2000
    started_at: Optional[float] = None
    note: str = ""
    source_mode: str = "SIM"


class RecordingSessionSummary(BaseModel):
    session_id: str
    symbols: list[str] = Field(default_factory=list)
    frame_count: int = 0
    started_at: float
    ended_at: float
    duration_sec: float = 0.0
    file_size_bytes: int = 0
    note: str = ""
    source_mode: str = "SIM"


class ReplayStepRequest(BaseModel):
    steps: int = Field(default=1, ge=1, le=200, description="本次确定性回放推进的帧数")
    reset: bool = Field(default=False, description="是否重置回放游标到第 0 帧重新播放")
    frame_index: Optional[int] = Field(default=None, ge=0, description="可选：直接跳转并应用指定索引帧（支持前端拖动条随机回放）")


class ReplayStepResponse(BaseModel):
    session_id: str
    cursor: int
    total_frames: int
    done: bool
    frames_applied: int
    last_frame_symbol: Optional[str] = None
    last_frame_price: Optional[float] = None
    last_frame_time: Optional[str] = None
    frame: Optional[dict[str, Any]] = None


class ArenaHistoryPoint(BaseModel):
    time_str: str
    timestamp: float
    equities: dict[str, float] = Field(default_factory=dict)
    pnl_pcts: dict[str, float] = Field(default_factory=dict)


class ArenaHistoryResponse(BaseModel):
    points: list[ArenaHistoryPoint] = Field(default_factory=list)


class AbnormalMonitorResponse(BaseModel):
    symbol: str
    name: str
    board: str
    benchmark_symbol: str
    benchmark_name: str
    last_price: float
    status: Literal["NORMAL", "APPROACHING_ABNORMAL", "ABNORMAL_TRIGGERED", "SEVERE_ABNORMAL_WARNING"]
    rule_3d_threshold_pct: float
    rule_10d_threshold_pct: float
    rule_30d_threshold_pct: float
    stock_return_3d_pct: float
    benchmark_return_3d_pct: float
    deviation_3d_pct: float
    headroom_3d_pct: float
    stock_return_10d_pct: float
    benchmark_return_10d_pct: float
    deviation_10d_pct: float
    headroom_10d_pct: float
    stock_return_30d_pct: float
    benchmark_return_30d_pct: float
    deviation_30d_pct: float
    headroom_30d_pct: float
    next_day_abnormal_trigger_price: float
    next_day_severe_trigger_price: float
    warning_summary: str


class QuantFactorsResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    last_price: float
    ret_1d_pct: float
    ret_5d_pct: float
    ret_20d_pct: float
    ret_60d_pct: float
    ma5: float
    ma10: float
    ma20: float
    ma60: float
    ma_alignment: Literal["BULLISH", "BEARISH", "MIXED"]
    dist_ma20_pct: float
    rsi_14: float
    kdj_k: float
    kdj_d: float
    kdj_j: float
    boll_zscore: float
    atr_14: float
    atr_pct: float
    realized_vol_20d_ann_pct: float
    amihud_illiquidity: float
    vol_ratio_5d: float
    vwap_deviation_pct: float
    obi_l5: float
    microprice_skew_bps: float
    vpin_toxicity: float
    band_1pct_rmb: float
    composite_alpha_score: float
    signal_regime: str


class StressTestRequest(BaseModel):
    shock_pcts: Optional[list[float]] = Field(
        default=None,
        description="自定义大盘冲击情景(%)列表，留空默认 [-3, -5, -7, -10, +5]",
    )


class PositionRiskItem(BaseModel):
    symbol: str
    name: str
    sector: str
    market_value: float
    weight_pct: float
    beta_csi300: float
    vol_ann_pct: float
    instant_liq_slippage_rmb: float
    unfillable_illiquid_rmb: float


class StressScenarioResult(BaseModel):
    scenario_name: str
    market_shock_pct: float
    projected_pnl_rmb: float
    projected_pnl_pct: float
    projected_net_equity: float
    projected_maintenance_ratio_pct: Optional[float] = None
    triggers_margin_call: bool = False


class PortfolioStressTestResponse(BaseModel):
    timestamp: float
    net_equity: float
    gross_exposure_rmb: float
    gross_exposure_pct: float
    portfolio_beta_csi300: float
    portfolio_vol_ann_pct: float
    var_95_1d_pct: float
    var_95_1d_rmb: float
    var_99_1d_pct: float
    var_99_1d_rmb: float
    cvar_95_1d_pct: float
    cvar_95_1d_rmb: float
    concentration_hhi: float
    top1_weight_pct: float
    instant_liquidation_slippage_rmb: float
    unfillable_illiquid_rmb: float
    sector_weights_pct: dict[str, float] = Field(default_factory=dict)
    position_risks: list[PositionRiskItem] = Field(default_factory=list)
    scenarios: list[StressScenarioResult] = Field(default_factory=list)


class MarginLiquidationRequest(BaseModel):
    threshold_pct: float = Field(default=130.0, ge=105.0, le=200.0, description="强平线维持担保比例(%)，A股标准默认 130%")
    target_ratio_pct: float = Field(default=150.0, ge=120.0, le=300.0, description="强平后目标恢复维持担保比例(%)")
    dry_run: bool = Field(default=True, description="True 仅模拟测算强平方案，False 真实在盘口市价强平并偿还两融负债")


class MarginLiquidationResponse(BaseModel):
    triggered: bool
    dry_run: bool
    maintenance_ratio_before_pct: Optional[float] = None
    maintenance_ratio_after_pct: Optional[float] = None
    debt_before_rmb: float
    debt_after_rmb: float
    repaid_rmb: float = 0.0
    liquidated_orders: list[dict[str, Any]] = Field(default_factory=list)
    message: str


class RoundTripTradeRecord(BaseModel):
    trade_no: int
    symbol: str
    name: str
    quantity: int
    entry_time: str
    exit_time: str
    holding_sec: float
    entry_price: float
    exit_price: float
    gross_pnl_rmb: float
    total_fees_rmb: float
    net_pnl_rmb: float
    net_return_pct: float
    outcome: Literal["WIN", "LOSS", "FLAT"]
    source: str = "HUMAN"


class SymbolPnlSummary(BaseModel):
    symbol: str
    name: str
    closed_trades: int
    win_rate_pct: float
    net_pnl_rmb: float
    total_fees_rmb: float
    avg_return_pct: float


class JournalEquityPoint(BaseModel):
    trade_no: int
    exit_time: str
    symbol: str
    name: str
    trade_pnl_rmb: float
    cum_net_pnl_rmb: float
    drawdown_rmb: float


class TradingJournalResponse(BaseModel):
    timestamp: float
    closed_trades: int
    win_trades: int
    loss_trades: int
    win_rate_pct: float
    total_gross_pnl_rmb: float
    total_fees_rmb: float
    total_net_pnl_rmb: float
    avg_win_rmb: float
    avg_loss_rmb: float
    payoff_ratio: float
    profit_factor: float
    expectancy_rmb: float
    max_consecutive_wins: int
    max_consecutive_losses: int
    avg_holding_sec: float
    max_realized_drawdown_rmb: float = 0.0
    best_trade: Optional[RoundTripTradeRecord] = None
    worst_trade: Optional[RoundTripTradeRecord] = None
    by_symbol: list[SymbolPnlSummary] = Field(default_factory=list)
    cumulative_pnl_curve: list[JournalEquityPoint] = Field(default_factory=list)
    trades: list[RoundTripTradeRecord] = Field(default_factory=list)


class PairsAnalyzeRequest(BaseModel):
    symbol_a: str
    symbol_b: str
    lookback_days: int = Field(default=60, ge=20, le=200)
    entry_z: float = Field(default=2.0, ge=0.5, le=5.0)
    exit_z: float = Field(default=0.5, ge=0.0, le=2.0)


class PairsSpreadPoint(BaseModel):
    date: str
    price_a: float
    price_b: float
    spread: float
    zscore: float


class PairsAnalyzeResponse(BaseModel):
    symbol_a: str
    name_a: str
    symbol_b: str
    name_b: str
    aligned_days: int
    hedge_ratio_beta: float
    intercept_alpha: float
    r_squared: float
    pearson_corr: float
    half_life_days: Optional[float] = None
    spread_mean: float
    spread_std: float
    current_spread: float
    current_zscore: float
    z_crossing_count: int = 0
    max_abs_zscore: float = 0.0
    signal: Literal["LONG_A_SHORT_B", "SHORT_A_LONG_B", "CLOSE_CONVERGED", "NEUTRAL"]
    cointegration_quality: Literal["STRONG", "MODERATE", "WEAK"]
    summary: str
    series: list[PairsSpreadPoint] = Field(default_factory=list)


class CreateSubAccountRequest(BaseModel):
    account_id: str = Field(..., pattern=r"^[a-zA-Z0-9_-]{2,32}$", description="子账户唯一标识，如 llm-gemini 或 quant-arb")
    label: str = Field(default="", description="子账户显示名称")
    initial_cash: float = Field(default=1_000_000.0, ge=10_000.0, le=1_000_000_000.0)
    t_plus_1_enabled: bool = True
    margin_enabled: bool = False
    max_leverage: float = Field(default=2.0, ge=1.1, le=3.0)


class SubAccountSummary(BaseModel):
    account_id: str
    label: str
    is_active: bool = False
    initial_cash: float
    available_cash: float
    market_value: float
    total_equity: float
    total_pnl: float
    total_pnl_pct: float
    realized_pnl: float
    win_rate_pct: float
    max_drawdown_pct: float
    trade_count: int
    positions_count: int
    margin_debt: float = 0.0
    trading_day: int = 1


class SubAccountsListResponse(BaseModel):
    active_account_id: str
    accounts: list[SubAccountSummary] = Field(default_factory=list)


class CorrelationMatrixRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="标的列表（2~15只），留空默认取自选池前8只")
    lookback_days: int = Field(default=60, ge=15, le=200)


class CorrelationSymbolStat(BaseModel):
    symbol: str
    name: str
    sector: str
    ann_return_pct: float
    ann_vol_pct: float
    beta_csi300: float
    sharpe_ratio: float
    avg_peer_corr: float


class CorrelationMatrixResponse(BaseModel):
    timestamp: float
    aligned_days: int
    symbols: list[str] = Field(default_factory=list)
    correlation_matrix: dict[str, dict[str, float]] = Field(default_factory=dict)
    symbol_stats: list[CorrelationSymbolStat] = Field(default_factory=list)
    most_correlated_pair: dict[str, Any] = Field(default_factory=dict)
    least_correlated_pair: dict[str, Any] = Field(default_factory=dict)


class RebalanceRequest(BaseModel):
    weighting_mode: Literal["CUSTOM", "EQUAL_WEIGHT", "INVERSE_VOL", "ALPHA_SCORE"] = "EQUAL_WEIGHT"
    symbols: list[str] = Field(default_factory=list, description="目标组合标的池（CUSTOM 模式下可省略改由 target_weights 键提供）")
    target_weights: dict[str, float] = Field(default_factory=dict, description="CUSTOM 模式下的目标权重，如 {'sh600519': 0.5, 'sh600036': 0.5}")
    cash_reserve_pct: float = Field(default=5.0, ge=0.0, le=90.0, description="保留现金缓冲比例(%)")
    min_trade_rmb: float = Field(default=2_000.0, ge=0.0, description="忽略低于该金额的微幅偏离调仓")
    liquidate_unlisted: bool = Field(default=False, description="True 时将不在目标清单内的现有持仓清仓（严格遵守 T+1）")
    order_type: OrderType = OrderType.BEST_5_IOC
    dry_run: bool = Field(default=True, description="True 仅测算调仓计划与偏离，False 按先卖后买顺序真实执行")
    source: str = "REBALANCE"


class RebalanceLegPlan(BaseModel):
    symbol: str
    name: str
    current_weight_pct: float
    target_weight_pct: float
    drift_pct: float
    action: Literal["BUY", "SELL", "HOLD"]
    planned_quantity: int = 0
    executed_quantity: int = 0
    ref_price: float = 0.0
    avg_fill_price: float = 0.0
    est_notional_rmb: float = 0.0
    order_id: Optional[str] = None
    status: Literal["PLANNED", "EXECUTED", "SKIPPED_DUST", "BLOCKED_T1", "REJECTED"] = "PLANNED"
    message: str = ""


class RebalanceResponse(BaseModel):
    weighting_mode: str
    dry_run: bool
    equity_before_rmb: float
    cash_reserve_pct: float
    target_weights_pct: dict[str, float] = Field(default_factory=dict)
    total_sell_rmb: float
    total_buy_rmb: float
    executed_legs: int = 0
    legs: list[RebalanceLegPlan] = Field(default_factory=list)


class ChipBinItem(BaseModel):
    price: float
    pct: float
    is_profit: bool = True


class ChipProfileResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    last_price: float
    bars_used: int
    profit_ratio_pct: float
    trapped_ratio_pct: float
    avg_cost: float
    peak_cost: float
    cost_low_90: float
    cost_high_90: float
    concentration_90_pct: float
    cost_low_70: float
    cost_high_70: float
    concentration_70_pct: float
    support_level: float
    resistance_level: float
    chip_regime: str
    bins: list[ChipBinItem] = Field(default_factory=list)


class AlertRuleCreateRequest(BaseModel):
    symbol: str
    metric: Literal[
        "PRICE_GTE",
        "PRICE_LTE",
        "CHANGE_PCT_GTE",
        "CHANGE_PCT_LTE",
        "OBI_L5_GTE",
        "OBI_L5_LTE",
        "VPIN_GTE",
        "LIMIT_UP_SEAL",
        "LIMIT_DOWN_SEAL",
    ]
    threshold: float = Field(default=0.0, description="触发阈值（涨跌停封板类可留 0）")
    one_shot: bool = Field(default=True, description="True 触发一次后自动解除，False 冷却后可重复触发")
    cooldown_sec: float = Field(default=30.0, ge=1.0, le=3600.0)
    note: str = ""


class AlertRuleRecord(BaseModel):
    alert_id: str
    symbol: str
    name: str
    metric: str
    threshold: float
    one_shot: bool = True
    cooldown_sec: float = 30.0
    status: Literal["ACTIVE", "TRIGGERED", "DISABLED"] = "ACTIVE"
    trigger_count: int = 0
    last_triggered_at: Optional[float] = None
    last_value: Optional[float] = None
    created_at: float
    note: str = ""


class WalkForwardRequest(BaseModel):
    symbol: str
    strategy: Literal["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"] = "MA_CROSS"
    period: Literal["1d", "60m", "30m"] = "1d"
    initial_cash: float = Field(default=1_000_000.0, gt=0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=50.0)
    folds: int = Field(default=3, ge=2, le=6)
    metric: Literal["sharpe_ratio", "sortino_ratio", "calmar_ratio", "total_return_pct", "alpha_pct"] = "sharpe_ratio"
    param_grid: dict[str, list[float]] = Field(default_factory=dict)
    stop_loss_pct: Optional[float] = Field(default=None, ge=1.0, le=50.0)
    take_profit_pct: Optional[float] = Field(default=None, ge=2.0, le=200.0)


class WalkForwardFoldResult(BaseModel):
    fold: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    train_bars: int
    test_bars: int
    selected_params: dict[str, float] = Field(default_factory=dict)
    is_return_pct: float
    is_sharpe: float
    is_max_drawdown_pct: float
    oos_return_pct: float
    oos_benchmark_pct: float
    oos_sharpe: float
    oos_max_drawdown_pct: float
    oos_trades: int


class WalkForwardResponse(BaseModel):
    symbol: str
    name: str
    strategy: str
    strategy_name: str
    period: str
    metric: str
    folds_completed: int
    is_avg_return_pct: float
    is_avg_sharpe: float
    oos_compounded_return_pct: float
    oos_avg_return_pct: float
    oos_avg_sharpe: float
    oos_worst_drawdown_pct: float
    walk_forward_efficiency: float
    overfit_risk_label: str
    folds: list[WalkForwardFoldResult] = Field(default_factory=list)


class MonteCarloRequest(BaseModel):
    symbol: str
    strategy: Literal["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"] = "MA_CROSS"
    period: Literal["1d", "60m", "30m"] = "1d"
    initial_cash: float = Field(default=1_000_000.0, gt=0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=50.0)
    params: dict[str, float] = Field(default_factory=dict)
    stop_loss_pct: Optional[float] = Field(default=None, ge=1.0, le=50.0)
    take_profit_pct: Optional[float] = Field(default=None, ge=2.0, le=200.0)
    simulations: int = Field(default=500, ge=50, le=3000)
    ruin_threshold_pct: float = Field(default=20.0, ge=5.0, le=80.0)
    seed: Optional[int] = None


class MonteCarloHistBin(BaseModel):
    bin_low_pct: float
    bin_high_pct: float
    bin_mid_pct: float
    count: int
    prob_pct: float


class MonteCarloResponse(BaseModel):
    symbol: str
    name: str
    strategy: str
    strategy_name: str
    period: str
    simulations: int
    resampling_basis: Literal["CLOSED_TRADES", "BAR_RETURNS"]
    sample_count: int
    initial_cash: float
    baseline_return_pct: float
    baseline_max_drawdown_pct: float
    p05_terminal_equity: float
    p25_terminal_equity: float
    p50_terminal_equity: float
    p75_terminal_equity: float
    p95_terminal_equity: float
    p05_return_pct: float
    p50_return_pct: float
    p95_return_pct: float
    p50_max_drawdown_pct: float
    p95_max_drawdown_pct: float
    prob_profit_pct: float
    prob_ruin_pct: float
    ruin_threshold_pct: float
    fan_percentiles: dict[str, list[float]] = Field(default_factory=dict)
    return_histogram: list[MonteCarloHistBin] = Field(default_factory=list)


class SymbolFeeBreakdown(BaseModel):
    symbol: str
    name: str
    fills_count: int
    turnover_rmb: float
    commission_rmb: float
    stamp_duty_rmb: float
    transfer_fee_rmb: float
    total_fee_rmb: float


class ComplianceReportResponse(BaseModel):
    timestamp: float
    account_id: str
    trading_day: int
    initial_cash_rmb: float
    total_equity_rmb: float
    net_pnl_rmb: float
    buy_notional_rmb: float
    sell_notional_rmb: float
    total_turnover_rmb: float
    total_commission_rmb: float
    total_stamp_duty_rmb: float
    total_transfer_fee_rmb: float
    total_trade_fees_rmb: float
    dividend_net_received_rmb: float
    dividend_tax_paid_rmb: float
    margin_interest_paid_rmb: float
    margin_interest_accrued_rmb: float
    effective_fee_bps: float
    fee_drag_on_initial_pct: float
    orders_total: int
    orders_filled: int
    orders_cancelled: int
    orders_rejected: int
    fills_total: int
    cancel_to_order_ratio_pct: float
    order_to_trade_ratio: float
    stp_prevented_count: int
    risk_reject_count: int
    margin_liquidation_count: int
    alert_triggered_count: int
    compliance_status: Literal["COMPLIANT", "ATTENTION_HIGH_CANCEL_RATIO", "WARNING_RISK_OR_MARGIN"]
    compliance_notes: list[str] = Field(default_factory=list)
    by_symbol_fees: list[SymbolFeeBreakdown] = Field(default_factory=list)


class CorporateCalendarEvent(BaseModel):
    event_date: str
    event_type: Literal["EARNINGS_DISCLOSURE", "EX_DIVIDEND", "EQUITY_RECORD", "REPORT_PERIOD"]
    title: str
    detail: str
    status: str = ""


class CorporateCalendarResponse(BaseModel):
    symbol: str
    code: str
    name: str
    source: str
    updated_at: float
    events: list[CorporateCalendarEvent] = Field(default_factory=list)


class FootprintLevel(BaseModel):
    price: float
    buy_lots: int
    sell_lots: int
    neutral_lots: int
    total_lots: int
    delta_lots: int
    delta_pct: float
    big_order_lots: int
    imbalance_flag: Literal["BUY_IMBALANCE", "SELL_IMBALANCE", "BALANCED"] = "BALANCED"


class CvdPoint(BaseModel):
    time_str: str
    price: float
    cvd_lots: int


class OrderflowFootprintResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    last_price: float
    ticks_analyzed: int
    total_buy_lots: int
    total_sell_lots: int
    cumulative_delta_lots: int
    delta_ratio_pct: float
    poc_price: float
    vah_price: float
    val_price: float
    value_area_vol_pct: float
    price_location: Literal["ABOVE_VAH", "INSIDE_VA", "BELOW_VAL"]
    buy_imbalance_levels: int
    sell_imbalance_levels: int
    cvd_divergence: Literal["BULLISH_ABSORPTION", "BEARISH_EXHAUSTION", "ALIGNED"]
    orderflow_summary: str
    levels: list[FootprintLevel] = Field(default_factory=list)
    cvd_series: list[CvdPoint] = Field(default_factory=list)


class TimeframeSignalItem(BaseModel):
    period: str
    bars_used: int
    last_close: float
    ma5: float
    ma20: float
    rsi_14: float
    macd_hist: float
    momentum_5bar_pct: float
    trend_bias: Literal["STRONG_BULL", "BULL", "NEUTRAL", "BEAR", "STRONG_BEAR"]
    score: float


class MtfConfluenceResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    last_price: float
    confluence_score: float
    aligned_bull_count: int
    aligned_bear_count: int
    overall_verdict: str
    timeframes: list[TimeframeSignalItem] = Field(default_factory=list)


class ExecutionSimRequest(BaseModel):
    symbol: str
    side: Side = Side.BUY
    quantity: int = Field(..., gt=0, description="计划执行总股数")
    horizon_minutes: float = Field(default=30.0, ge=1.0, le=240.0, description="计划拆单执行时间窗口(分钟)")
    slices: int = Field(default=10, ge=2, le=40, description="离散切片数量")
    urgency: Literal["PASSIVE", "BALANCED", "URGENT"] = "BALANCED"


class ExecutionScheduleOption(BaseModel):
    strategy: Literal["INSTANT_SWEEP", "TWAP", "VWAP_ASHARE_U", "POV_15", "ALMGREN_CHRISS_OPT"]
    label: str
    slices: int
    est_duration_min: float
    participation_rate_pct: float
    spread_cost_bps: float
    temporary_impact_bps: float
    permanent_impact_bps: float
    expected_is_bps: float
    timing_risk_std_bps: float
    risk_adjusted_score_bps: float
    est_total_cost_rmb: float
    slice_weights: list[float] = Field(default_factory=list)


class ExecutionSimResponse(BaseModel):
    symbol: str
    name: str
    side: Side
    quantity: int
    ref_price: float
    order_notional_rmb: float
    adv_rmb: float
    order_pct_of_adv: float
    daily_vol_pct: float
    band_1pct_rmb: float
    urgency: str
    recommended_strategy: str
    recommendation_reason: str
    options: list[ExecutionScheduleOption] = Field(default_factory=list)


class PortfolioOptimizeRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="优化标的池（留空默认自选前6只）")
    objective: Literal["MAX_SHARPE", "MIN_VOLATILITY", "RISK_PARITY", "MAX_DIVERSIFICATION"] = "RISK_PARITY"
    lookback_days: int = Field(default=90, ge=25, le=240)
    risk_free_rate_pct: float = Field(default=2.0, ge=0.0, le=10.0, description="无风险利率(年化%，参考中国10年期国债)")
    min_weight_pct: float = Field(default=0.0, ge=0.0, le=45.0, description="单票最低权重(%)")
    max_weight_pct: float = Field(default=50.0, ge=10.0, le=100.0, description="单票最高权重上限(%)")
    shrinkage_alpha: Optional[float] = Field(default=None, ge=0.0, le=0.8, description="可选协方差压缩系数（留空自动 Ledoit-Wolf 自适应压缩）")


class OptimizedAssetAllocation(BaseModel):
    symbol: str
    name: str
    weight_pct: float
    expected_ann_return_pct: float
    ann_vol_pct: float
    marginal_risk_pct: float
    risk_contribution_pct: float


class FrontierPoint(BaseModel):
    ann_vol_pct: float
    expected_ann_return_pct: float
    sharpe_ratio: float
    weights_pct: dict[str, float] = Field(default_factory=dict)


class PortfolioOptimizeResponse(BaseModel):
    timestamp: float
    objective: str
    aligned_days: int
    shrinkage_alpha: float
    risk_free_rate_pct: float
    expected_ann_return_pct: float
    ann_vol_pct: float
    sharpe_ratio: float
    diversification_ratio: float
    allocations: list[OptimizedAssetAllocation] = Field(default_factory=list)
    efficient_frontier: list[FrontierPoint] = Field(default_factory=list)
    rebalance_target_weights: dict[str, float] = Field(default_factory=dict)


class RrgRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="轮动监测标的池（留空默认自选池前8只）")
    benchmark: str = Field(default="sh000300", description="相对强弱基准指数，默认沪深300 sh000300")
    lookback_days: int = Field(default=80, ge=35, le=220)
    tail_length: int = Field(default=6, ge=2, le=15, description="返回最近 N 期轮动尾迹坐标")


class RrgPoint(BaseModel):
    date: str
    rs_ratio: float
    rs_momentum: float


class RrgSymbolItem(BaseModel):
    symbol: str
    name: str
    sector: str
    quadrant: Literal["LEADING", "WEAKENING", "LAGGING", "IMPROVING"]
    quadrant_cn: str
    rs_ratio: float
    rs_momentum: float
    distance_from_center: float
    heading_deg: float
    relative_return_20d_pct: float
    tail: list[RrgPoint] = Field(default_factory=list)


class RrgResponse(BaseModel):
    timestamp: float
    benchmark: str
    aligned_days: int
    quadrant_counts: dict[str, int] = Field(default_factory=dict)
    items: list[RrgSymbolItem] = Field(default_factory=list)


class AlphaRankRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="横截面打分股票池（留空默认全部自选池）")
    preset: Literal["BALANCED_ALPHA", "MOMENTUM_LEADER", "LOW_VOL_DEFENSIVE", "MICROSTRUCTURE_FLOW"] = "BALANCED_ALPHA"
    factor_weights: dict[str, float] = Field(default_factory=dict, description="可选自定义六大因子权重（momentum/trend/meanrev/low_vol/microflow/liquidity）")
    top_k: int = Field(default=3, ge=1, le=15, description="生成前 K 只等权调仓字典")


class AlphaRankItem(BaseModel):
    rank: int
    symbol: str
    name: str
    sector: str
    last_price: float
    change_pct: float
    composite_z: float
    percentile: float
    rating: Literal["STRONG_BUY", "OVERWEIGHT", "NEUTRAL", "UNDERWEIGHT"]
    pillar_zscores: dict[str, float] = Field(default_factory=dict)


class AlphaRankResponse(BaseModel):
    timestamp: float
    preset: str
    weights_used: dict[str, float] = Field(default_factory=dict)
    universe_size: int
    long_short_spread_z: float = 0.0
    rankings: list[AlphaRankItem] = Field(default_factory=list)
    top_k_rebalance_weights: dict[str, float] = Field(default_factory=dict)


class HotRankItem(BaseModel):
    rank: int
    symbol: str
    code: str
    name: str
    hot_score: float
    change_pct: float
    popularity_tag: str = ""
    concept_tags: list[str] = Field(default_factory=list)


class HotRankResponse(BaseModel):
    timestamp: float
    source: str
    items: list[HotRankItem] = Field(default_factory=list)


class StockVolumeProfileResponse(BaseModel):
    symbol: str
    code: str
    name: str
    source: str
    updated_at: float
    cap_tier: Literal["MICRO", "SMALL", "MID", "MEGA"]
    float_cap_yi: float
    adv_5d_rmb: float
    adv_20d_rmb: float
    adv_20d_lots: int
    avg_turnover_rate_20d_pct: float
    realized_vol_20d_pct: float
    real_daily_prints: int
    real_trades_per_min: float
    tick_lots_p25: int
    tick_lots_median: int
    tick_lots_p75: int
    tick_lots_p90: int
    avg_trade_rmb: float
    retail_trade_share_pct: float
    big_trade_share_pct: float
    ths_hot_rank: Optional[int] = None
    ths_hot_score: float = 0.0
    popularity_tag: str = ""
    # Real 5-Level Orderbook Depth Shape & Spread DNA
    real_l1_to_l5_rmb: float = 0.0
    real_l1_share_pct: float = 0.0
    real_spread_bps: float = 0.0
    real_level_weights: list[float] = Field(default_factory=list)
    # Empirical Intraday Tick-Stream Hawkes Burstiness, Heavy-Tail, Buy-Aggressor & Order-Splitting Sign Persistence DNA
    empirical_buy_aggressor_pct: float = 50.0
    tick_burstiness_cv: float = 1.0
    heavy_tail_ratio: float = 3.0
    empirical_sign_acf1: float = 0.08
    empirical_mean_sign_run: float = 2.1


class MarketAttentionResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    cap_tier: str
    last_price: float
    change_pct: float
    rapid_3m_change_pct: float
    attention_score: float
    visibility_stage: Literal["UNNOTICED", "RADAR_ALERT", "GAINERS_LIST", "HOT_RANK_FRENZY", "LIMIT_BOARD_FOCUS"]
    visibility_label: str
    discovery_elasticity: float
    retail_entry_rate_mult: float
    retail_fomo_sentiment: float
    retail_agent_share_pct: float
    base_trades_per_min: float
    effective_trades_per_min: float
    retail_bid_expansion_mult: float
    ths_hot_rank: Optional[int] = None
    volume_profile_source: str = ""
    summary: str = ""


class SectorLeaderInfo(BaseModel):
    symbol: str
    name: str
    sector: str
    concept_tags: list[str] = Field(default_factory=list)
    change_pct: float
    attention_score: float
    board_state: str = "NONE"
    is_limit_up: bool = False
    direction: Literal["BULL_LEADER", "BEAR_DRAG"] = "BULL_LEADER"


class SectorPeerContagionItem(BaseModel):
    symbol: str
    name: str
    sector: str
    cap_tier: str
    leader_symbol: str
    leader_name: str
    shared_link: str
    attention_boost: float
    drift_boost_bps: float
    retail_entry_rate_mult: float
    visibility_label: str


class SectorContagionResponse(BaseModel):
    timestamp: float
    active_leaders: list[SectorLeaderInfo] = Field(default_factory=list)
    peer_resonances: list[SectorPeerContagionItem] = Field(default_factory=list)
    summary: str = ""


class SimLhbSeatItem(BaseModel):
    rank: int
    seat_name: str
    seat_type: Literal["USER", "HOTMONEY", "WHALE", "INST", "QUANT", "RETAIL", "AI_BOT", "MM"]
    seat_alias: str = ""
    seat_style_tag: str = ""
    next_day_premium_hint: str = ""
    buy_rmb: float
    sell_rmb: float
    net_rmb: float
    buy_pct_of_turnover: float
    sell_pct_of_turnover: float
    is_user: bool = False


class SimLhbHistoryEntry(BaseModel):
    trading_date: str
    change_pct: float = 0.0
    qualified: bool = False
    top_buyer_alias: str = ""
    top_buyer_seat: str = ""
    top_buyer_net_rmb: float = 0.0
    hotmoney_net_rmb: float = 0.0
    institutional_net_rmb: float = 0.0
    retail_net_rmb: float = 0.0
    user_net_rmb: float = 0.0


class SimLhbResponse(BaseModel):
    symbol: str
    name: str
    trading_date: str
    last_price: float
    change_pct: float
    amplitude_pct: float
    turnover_rate_pct: float
    total_turnover_rmb: float
    qualified_for_lhb: bool
    qualify_reasons: list[str] = Field(default_factory=list)
    top_buyers: list[SimLhbSeatItem] = Field(default_factory=list)
    top_sellers: list[SimLhbSeatItem] = Field(default_factory=list)
    user_buy_rank: Optional[int] = None
    user_sell_rank: Optional[int] = None
    user_buy_rmb: float = 0.0
    user_sell_rmb: float = 0.0
    user_net_rmb: float = 0.0
    hotmoney_net_rmb: float = 0.0
    institutional_net_rmb: float = 0.0
    retail_net_rmb: float = 0.0
    recent_history: list[SimLhbHistoryEntry] = Field(default_factory=list)
    summary: str = ""


class MarketRegimeResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    bars_used: int
    hurst_exponent: float
    adx_14: float
    plus_di_14: float
    minus_di_14: float
    efficiency_ratio_20: float
    realized_vol_5d_ann_pct: float
    realized_vol_20d_ann_pct: float
    vol_ratio_5_20: float
    vol_regime: Literal["VOL_SQUEEZE", "NORMAL_VOL", "VOL_EXPANSION"]
    regime: Literal[
        "STRONG_UPTREND",
        "STRONG_DOWNTREND",
        "VOL_SQUEEZE_BREAKOUT_WATCH",
        "MEAN_REVERTING_RANGE",
        "HIGH_VOL_CHOP",
        "MILD_TREND",
    ]
    regime_cn: str
    recommended_strategy: str
    summary: str


class ChartPatternHit(BaseModel):
    pattern_code: str
    pattern_cn: str
    date: str
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    confidence: float
    price_level: float
    rationale: str


class ChartPatternsResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    bars_scanned: int
    bullish_count: int
    bearish_count: int
    net_bias: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    patterns: list[ChartPatternHit] = Field(default_factory=list)
    summary: str = ""


class ShortlineRadarEvent(BaseModel):
    event_id: str
    symbol: str
    name: str
    cap_tier: str
    time_str: str
    timestamp: float
    event_type: Literal[
        "ROCKET_LAUNCH",
        "RAPID_DIVE",
        "BIG_BUY_SWEEP",
        "BIG_SELL_DUMP",
        "LIMIT_UP_SEAL",
        "LIMIT_UP_BREAK",
        "LIMIT_UP_RESEAL",
        "LIMIT_DOWN_SEAL",
        "DISCOVERY_SURGE",
        "SECTOR_RESONANCE",
        "TAIL_RUSH",
        "EXCHANGE_SURVEILLANCE",
    ]
    label_cn: str
    direction: Literal["BULL", "BEAR", "NEUTRAL"]
    price: float
    change_pct: float
    amount_rmb: float = 0.0
    detail: str


class ShortlineRadarResponse(BaseModel):
    timestamp: float
    total_count: int
    events: list[ShortlineRadarEvent] = Field(default_factory=list)


class EmotionCycleResponse(BaseModel):
    timestamp: float
    emotion_score: float
    cycle_stage: Literal["ICE_POINT", "RECOVERY", "FERMENTATION", "CLIMAX", "DIVERGENCE_EBB"]
    cycle_cn: str
    live_limit_up_count: int = 0
    live_limit_down_count: int = 0
    live_max_streak: int = 0
    sim_sealed_up_count: int = 0
    sim_broken_board_count: int = 0
    sim_big_noodle_count: int = 0
    sim_seal_success_rate_pct: float = 100.0
    avg_attention_score: float = 15.0
    avg_retail_entry_mult: float = 1.0
    suggested_position_cap_pct: float = 50.0
    strategy_playbook: str = ""
    summary: str = ""


class ExposureBucket(BaseModel):
    label: str
    gross_rmb: float
    net_rmb: float
    weight_pct: float
    unrealized_pnl_rmb: float
    count: int


class PositionLiquidityHealth(BaseModel):
    symbol: str
    name: str
    side: Literal["LONG", "SHORT"]
    sector: str
    cap_tier: str
    board: str
    market_value_rmb: float
    weight_pct: float
    t1_locked_pct: float = 0.0
    adv_20d_rmb: float = 0.0
    days_to_liquidate_10pct_adv: float = 0.0
    band_1pct_rmb: float = 0.0
    est_exit_impact_pct: float = 0.0
    overhead_chip_pressure: float = 0.0
    board_state: str = "NONE"
    attention_score: float = 15.0


class PortfolioAttributionResponse(BaseModel):
    timestamp: float
    account_id: str
    total_equity_rmb: float
    cash_weight_pct: float
    long_exposure_rmb: float
    short_exposure_rmb: float
    gross_exposure_rmb: float
    net_exposure_rmb: float
    gross_exposure_pct: float
    net_exposure_pct: float
    t1_locked_weight_pct: float
    weighted_days_to_liquidate: float
    hhi_index: float = 0.0
    effective_positions: float = 0.0
    top1_weight_pct: float = 0.0
    diversification_grade: str = "空仓"
    sector_exposures: list[ExposureBucket] = Field(default_factory=list)
    cap_tier_exposures: list[ExposureBucket] = Field(default_factory=list)
    board_exposures: list[ExposureBucket] = Field(default_factory=list)
    positions_health: list[PositionLiquidityHealth] = Field(default_factory=list)
    risk_warnings: list[str] = Field(default_factory=list)
    summary: str = ""


class HydrateHotStocksRequest(BaseModel):
    limit: int = Field(default=5, ge=1, le=15, description="最多装载并标定的热门股数量")
    cap_tiers: list[str] = Field(
        default_factory=lambda: ["MICRO", "SMALL", "MID"],
        description="目标市值流动性分层（MICRO / SMALL / MID / MEGA），留空不限分层",
    )
    add_to_watchlist: bool = Field(default=True, description="True 时自动加入自选监控池并持久化")


class HydratedHotStockItem(BaseModel):
    symbol: str
    name: str
    ths_hot_rank: Optional[int] = None
    change_pct: float = 0.0
    cap_tier: str
    float_cap_yi: float
    adv_20d_rmb: float
    real_trades_per_min: float
    tick_lots_median: int
    retail_trade_share_pct: float
    band_1pct_rmb: float
    concept_tags: list[str] = Field(default_factory=list)
    popularity_tag: str = ""


class HydrateHotStocksResponse(BaseModel):
    timestamp: float
    scanned_hot_count: int
    hydrated_count: int
    items: list[HydratedHotStockItem] = Field(default_factory=list)
    summary: str = ""


class ImpactMatrixRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="待对比标的列表，留空默认取自选池前8只")
    order_rmb: float = Field(default=1_000_000.0, ge=50_000.0, le=50_000_000.0, description="统一对比的模拟大单金额（元），默认 ¥100万")
    hydrate_real_volume: bool = Field(default=True, description="True 时先拉取并标定各股真实逐笔量能 DNA")


class ImpactMatrixRow(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    float_cap_yi: float
    adv_20d_rmb: float
    real_trades_per_min: float
    tick_lots_median: int
    retail_trade_share_pct: float
    last_price: float
    band_1pct_rmb: float
    ask5_rmb: float
    bid5_rmb: float
    test_quantity: int
    buy_fill_pct: float
    buy_slippage_bps: float
    buy_exhausts_book: bool
    sell_fill_pct: float
    sell_slippage_bps: float
    sell_exhausts_book: bool
    attention_score: float
    retail_entry_rate_mult: float


class ImpactTierSummary(BaseModel):
    cap_tier: str
    tier_label_cn: str
    stock_count: int
    avg_band_1pct_rmb: float
    avg_bid5_rmb: float
    avg_ask5_rmb: float
    avg_buy_slippage_bps: float
    avg_sell_slippage_bps: float
    avg_buy_fill_pct: float
    avg_sell_fill_pct: float
    exhaustion_count: int = 0


class ImpactMatrixResponse(BaseModel):
    timestamp: float
    order_rmb: float
    rows: list[ImpactMatrixRow] = Field(default_factory=list)
    tier_summary: list[ImpactTierSummary] = Field(default_factory=list)
    summary: str = ""


class CircuitBreakerConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    max_drawdown_pct: Optional[float] = Field(default=None, ge=0.5, le=80.0)
    max_daily_loss_pct: Optional[float] = Field(default=None, ge=0.5, le=50.0)
    max_orders_per_minute: Optional[int] = Field(default=None, ge=2, le=500)
    kill_switch_active: Optional[bool] = None
    auto_cancel_open_on_trip: Optional[bool] = None
    auto_pause_algos_on_trip: Optional[bool] = None
    reset_trip: bool = Field(default=False, description="True 时手动解除已触发的熔断锁定")


class CircuitBreakerStatusResponse(BaseModel):
    enabled: bool
    tripped: bool
    kill_switch_active: bool
    trip_reason: str = ""
    tripped_at: Optional[float] = None
    max_drawdown_pct: float
    max_daily_loss_pct: float
    max_orders_per_minute: int
    auto_cancel_open_on_trip: bool
    auto_pause_algos_on_trip: bool
    current_drawdown_pct: float
    current_day_pnl_pct: float
    orders_last_60s: int
    summary: str = ""


class SimCapitalFlowPoint(BaseModel):
    time_str: str
    price: float
    main_net_rmb: float
    retail_net_rmb: float
    super_large_net_rmb: float
    large_net_rmb: float


class SimCapitalFlowResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    last_price: float
    change_pct: float
    total_turnover_rmb: float
    super_large_buy_rmb: float = 0.0
    super_large_sell_rmb: float = 0.0
    super_large_net_rmb: float = 0.0
    large_buy_rmb: float = 0.0
    large_sell_rmb: float = 0.0
    large_net_rmb: float = 0.0
    medium_buy_rmb: float = 0.0
    medium_sell_rmb: float = 0.0
    medium_net_rmb: float = 0.0
    small_buy_rmb: float = 0.0
    small_sell_rmb: float = 0.0
    small_net_rmb: float = 0.0
    main_net_rmb: float = 0.0
    main_net_pct: float = 0.0
    retail_net_rmb: float = 0.0
    retail_net_pct: float = 0.0
    flow_pattern: str = "盘面均衡博弈"
    curve: list[SimCapitalFlowPoint] = Field(default_factory=list)
    summary: str = ""


class CatalystShockRequest(BaseModel):
    symbol: str
    catalyst_type: Literal[
        "EARNINGS_BEAT",
        "POLICY_TAILWIND",
        "MAJOR_CONTRACT",
        "REGULATORY_INQUIRY",
        "SHAREHOLDER_REDUCE",
        "EARNINGS_MISS",
    ] = "POLICY_TAILWIND"
    intensity: float = Field(default=1.0, ge=0.4, le=2.0, description="冲击强度倍率 (0.4~2.0)")
    headline: str = Field(default="", description="可选自定义快讯标题")
    propagate_to_sector: bool = Field(default=True, description="True 时同步向同板块/同概念标的传导板块共振冲击")


class CatalystShockResponse(BaseModel):
    symbol: str
    name: str
    catalyst_type: str
    headline: str
    direction: Literal["BULL", "BEAR"]
    fair_value_shift_pct: float
    attention_before: float
    attention_after: float
    retail_entry_rate_mult: float
    affected_sector_peers: list[str] = Field(default_factory=list)
    summary: str = ""


class KeyPriceLevel(BaseModel):
    price: float
    distance_pct: float
    kind: Literal["RESISTANCE", "SUPPORT", "PIVOT"]
    source: str
    label: str
    strength: int = Field(default=3, ge=1, le=5)


class KeyLevelsResponse(BaseModel):
    symbol: str
    name: str
    timestamp: float
    last_price: float
    vwap: float
    vwap_upper_1s: float
    vwap_lower_1s: float
    vwap_upper_2s: float
    vwap_lower_2s: float
    vwap_zscore: float
    nearest_resistance: Optional[KeyPriceLevel] = None
    nearest_support: Optional[KeyPriceLevel] = None
    reward_risk_ratio: Optional[float] = None
    resistances: list[KeyPriceLevel] = Field(default_factory=list)
    supports: list[KeyPriceLevel] = Field(default_factory=list)
    summary: str = ""


class LiveCalibrationRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="指定待标定标的列表，留空时标定全自选池")
    include_hot_top_n: int = Field(default=6, ge=0, le=20, description="顺带采集同花顺实时人气热榜前N只活跃股写入标定")
    sync_prices: bool = Field(default=False, description="True 时若标的当前无用户挂单与持仓，同步将拟真现价对齐至实盘现价")
    refresh_profiles: bool = Field(default=True, description="True 时同步拉取腾讯实时逐笔与20日K线量能DNA")
    sync_intraday: bool = Field(default=False, description="True 时同步将今日实盘 09:30 至此刻的真实分时曲线与均价线注入空闲拟真标的")


class LiveCalibrationSymbolDiff(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    live_price: float = 0.0
    sim_price: float = 0.0
    live_change_pct: float = 0.0
    live_volume_ratio: float = 1.0
    live_turnover_wan: float = 0.0
    adv_20d_wan: float = 0.0
    live_l5_rmb: float = 0.0
    sim_l5_rmb: float = 0.0
    l5_ratio_sim_to_live: Optional[float] = None
    live_spread_bps: float = 0.0
    sim_spread_bps: float = 0.0
    live_trades_per_min: float = 0.0
    sim_effective_tpm: float = 0.0
    live_retail_share_pct: float = 0.0
    ths_hot_rank: Optional[int] = None
    book_valid_continuous: bool = False
    calibration_status: str = ""


class LiveCalibrationReportResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_phase: str
    calibrated_count: int = 0
    continuous_book_samples: int = 0
    hot_stocks_synced: int = 0
    avg_depth_fidelity_pct: float = 0.0
    avg_tpm_fidelity_pct: float = 0.0
    auto_sync_enabled: bool = True
    last_auto_sync_at: Optional[float] = None
    items: list[LiveCalibrationSymbolDiff] = Field(default_factory=list)
    summary: str = ""


class LiveSectorWindItem(BaseModel):
    sector: str
    change_pct: float
    net_flow_rmb: float = 0.0
    wind_score: float = 0.0
    drift_bias_bps: float = 0.0
    lead_name: str = ""
    lead_change_pct: float = 0.0
    matched_sim_symbols: list[str] = Field(default_factory=list)


class LiveWindSyncRequest(BaseModel):
    mirror_live_wind: Optional[bool] = Field(default=None, description="是否开启实盘大盘指数与行业板块风口实时映射至拟真盘")
    live_shadow_enabled: Optional[bool] = Field(default=None, description="是否开启实盘影子公允价值跟踪（仿真盘随实盘涨跌幅柔和跟随）")
    shadow_strength: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="影子跟踪牵引强度 (0.0~1.0)")
    refresh_now: bool = Field(default=True, description="True 时立即拉取最新实盘指数/涨跌停宽度/行业资金风口")


class LiveMarketWindResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_phase: str
    mirror_live_wind: bool = True
    live_shadow_enabled: bool = False
    shadow_strength: float = 0.25
    index_composite_chg_pct: float = 0.0
    live_limit_up_count: int = 0
    live_limit_down_count: int = 0
    live_max_streak: int = 0
    market_wind_regime: Literal["STRONG_BULL", "MILD_BULL", "ROTATION", "MILD_BEAR", "PANIC_SELL"] = "ROTATION"
    market_drift_bias_bps: float = 0.0
    hot_concepts: list[str] = Field(default_factory=list)
    top_bull_sectors: list[LiveSectorWindItem] = Field(default_factory=list)
    top_bear_sectors: list[LiveSectorWindItem] = Field(default_factory=list)
    summary: str = ""


class LiveOrderbookRadarItem(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    last_price: float
    change_pct: float
    volume_ratio: float = 1.0
    bid5_rmb: float = 0.0
    ask5_rmb: float = 0.0
    obi_l5: float = 0.0
    microprice_skew_bps: float = 0.0
    whale_bid_wall_price: Optional[float] = None
    whale_bid_wall_rmb: float = 0.0
    whale_ask_wall_price: Optional[float] = None
    whale_ask_wall_rmb: float = 0.0
    is_limit_up: bool = False
    is_limit_down: bool = False
    seal_amount_rmb: float = 0.0
    anomaly_score: float = 0.0
    signal_tag: str = "多空均衡"
    detail: str = ""


class LiveOrderbookRadarResponse(BaseModel):
    timestamp: float
    cst_time: str
    source_mode: str = "LIVE"
    scanned_count: int = 0
    top_bull_imbalance: list[LiveOrderbookRadarItem] = Field(default_factory=list)
    top_bear_imbalance: list[LiveOrderbookRadarItem] = Field(default_factory=list)
    all_items: list[LiveOrderbookRadarItem] = Field(default_factory=list)
    summary: str = ""


class ImpactCurvePoint(BaseModel):
    order_rmb: float
    quantity_shares: int
    buy_fill_pct: float
    buy_avg_price: float
    buy_slippage_bps: float
    buy_levels_swept: int
    buy_exhausts_book: bool
    sell_fill_pct: float
    sell_avg_price: float
    sell_slippage_bps: float
    sell_levels_swept: int
    sell_exhausts_book: bool


class ImpactCurveResponse(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    source_mode: str
    timestamp: float
    last_price: float
    spread_bps: float
    bid5_rmb: float
    ask5_rmb: float
    adv_20d_rmb: float
    kyle_lambda_buy_bps_per_1m: float
    kyle_lambda_sell_bps_per_1m: float
    capacity_50bps_buy_rmb: float
    capacity_50bps_sell_rmb: float
    breakout_ask5_rmb: float
    breakout_bid5_rmb: float
    points: list[ImpactCurvePoint] = Field(default_factory=list)
    summary: str = ""


class StreakTierGroup(BaseModel):
    streak: int
    label: str
    count: int
    stocks: list[LimitPoolStock] = Field(default_factory=list)


class ThemeLimitCount(BaseModel):
    theme: str
    limit_up_count: int
    broken_count: int = 0
    lead_name: str = ""
    max_streak: int = 1


class StreakLadderResponse(BaseModel):
    timestamp: float
    cst_time: str
    trade_date: str
    source: str
    sealed_limit_up_count: int = 0
    broken_board_count: int = 0
    limit_down_count: int = 0
    broken_board_rate_pct: float = 0.0
    seal_success_rate_pct: float = 100.0
    max_streak: int = 0
    space_dragon: Optional[LimitPoolStock] = None
    relay_ecology_label: str = "良性轮动接力"
    tiers: list[StreakTierGroup] = Field(default_factory=list)
    dominant_themes: list[ThemeLimitCount] = Field(default_factory=list)
    broken_samples: list[LimitPoolStock] = Field(default_factory=list)
    limit_down_samples: list[LimitPoolStock] = Field(default_factory=list)
    summary: str = ""


class FidelityHistoryPoint(BaseModel):
    timestamp: float
    cst_time: str
    market_phase: str
    calibrated_count: int
    continuous_book_samples: int
    avg_depth_fidelity_pct: float
    avg_tpm_fidelity_pct: float
    market_wind_regime: str = "ROTATION"
    live_limit_up_count: int = 0
    live_broken_rate_pct: float = 0.0


class FidelityHistoryResponse(BaseModel):
    timestamp: float
    samples_count: int
    latest_depth_fidelity_pct: float = 0.0
    avg_session_depth_fidelity_pct: float = 0.0
    latest_tpm_fidelity_pct: float = 0.0
    live_broken_rate_pct: float = 0.0
    points: list[FidelityHistoryPoint] = Field(default_factory=list)
    summary: str = ""


class SyncLiveIntradayRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, description="待同步今日实盘分时走势的标的列表，留空默认同步全自选池")
    skip_user_active: bool = Field(default=True, description="True 时跳过用户当前已有持仓或活动挂单的标的，保证无损同步")


class SyncLiveIntradayResponse(BaseModel):
    timestamp: float
    cst_time: str
    synced_count: int = 0
    skipped_active_count: int = 0
    avg_minute_bars: float = 0.0
    synced_symbols: list[str] = Field(default_factory=list)
    summary: str = ""


class OrbScannerItem(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    source_mode: str
    last_price: float
    change_pct: float
    bars_count: int
    orb15_high: float
    orb15_low: float
    orb30_high: float
    orb30_low: float
    orb_state: Literal[
        "BREAKOUT_ABOVE_ORB30",
        "BREAKOUT_ABOVE_ORB15",
        "INSIDE_RANGE",
        "BREAKDOWN_BELOW_ORB15",
        "BREAKDOWN_BELOW_ORB30",
    ]
    intraday_vwap: float
    dist_to_vwap_pct: float
    above_vwap_bar_pct: float
    vwap_reclaim_signal: str
    intraday_strength_score: float
    summary: str = ""


class OrbScannerResponse(BaseModel):
    timestamp: float
    cst_time: str
    source_mode: str
    scanned_count: int = 0
    breakout_leaders: list[OrbScannerItem] = Field(default_factory=list)
    breakdown_laggards: list[OrbScannerItem] = Field(default_factory=list)
    all_items: list[OrbScannerItem] = Field(default_factory=list)
    summary: str = ""


class SmartOrderSizeRequest(BaseModel):
    symbol: str
    side: Side = Side.BUY
    risk_budget_pct: float = Field(default=1.5, ge=0.1, le=20.0, description="单笔最大风险预算占账户净值百分比 (%)")
    stop_loss_pct: float = Field(default=3.0, ge=0.5, le=25.0, description="计划止损幅度 (%)")
    take_profit_pct: float = Field(default=8.0, ge=0.5, le=100.0, description="计划目标止盈幅度 (%)")
    max_slippage_bps: float = Field(default=25.0, ge=1.0, le=500.0, description="允许最大单次扫盘滑点上限 (bp)")
    max_book_participation_pct: float = Field(default=35.0, ge=5.0, le=100.0, description="单笔最多消耗五档可见深度占比 (%)")
    target_notional_rmb: Optional[float] = Field(default=None, ge=1000.0, description="可选指定意向金额，留空由风险预算反推")
    use_margin: bool = Field(default=False, description="是否计入两融融资购买力进行买入算仓（ST标的自动禁用）")
    source_mode: Literal["AUTO", "SIM", "LIVE"] = "AUTO"


class SmartOrderSizeResponse(BaseModel):
    symbol: str
    name: str
    board: str
    cap_tier: str
    side: Side
    source_mode: str
    ref_price: float
    account_equity_rmb: float
    available_cash_rmb: float
    margin_buying_power_applied: bool = False
    risk_budget_notional_rmb: float
    liquidity_capped_notional_rmb: float
    recommended_quantity: int
    recommended_notional_rmb: float
    expected_slippage_bps: float
    est_avg_price: float
    l5_depth_rmb: float
    book_participation_pct: float
    binding_constraint: Literal["RISK_BUDGET", "CASH_LIMIT", "POSITION_T1_LIMIT", "SLIPPAGE_CAP", "BOOK_DEPTH_CAP", "BOARD_MIN_LOT"]
    recommended_algo: Literal["LIMIT", "BEST_5_IOC", "ICEBERG", "TWAP", "VWAP", "POV"]
    suggested_slices: int = 1
    stop_loss_price: float = 0.0
    take_profit_price: float = 0.0
    max_loss_rmb: float = 0.0
    target_profit_rmb: float = 0.0
    risk_reward_ratio: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    summary: str = ""


class ExecutionQualityBucket(BaseModel):
    bucket: str
    orders_count: int
    filled_notional_rmb: float
    avg_slippage_bps: float
    maker_ratio_pct: float
    total_fee_rmb: float


class ExecutionQualityResponse(BaseModel):
    timestamp: float
    total_filled_orders: int
    total_fills: int
    total_notional_rmb: float
    overall_score: float
    weighted_slippage_bps: float
    total_slippage_cost_rmb: float
    price_improvement_rmb: float
    total_fees_rmb: float
    fee_drag_bps: float
    maker_fill_ratio_pct: float
    by_cap_tier: list[ExecutionQualityBucket] = Field(default_factory=list)
    by_order_type: list[ExecutionQualityBucket] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    summary: str = ""


class ReturnFactsSnapshot(BaseModel):
    n_minutes: int = 0
    sigma_1m_bps: float = 0.0
    excess_kurtosis: float = 0.0
    acf1_ret: float = 0.0
    abs_acf_1_5: float = 0.0
    jump_freq_pct: float = 0.0
    max_abs_move_bps: float = 0.0
    zero_ret_pct: float = 0.0
    vol_absret_corr: float = 0.0
    vol_p95_med_ratio: float = 0.0
    zero_vol_min_pct: float = 0.0
    tick_bps: float = 0.0
    range_pct: float = 0.0


class StylizedFactsItem(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    last_price: float
    live: ReturnFactsSnapshot
    sim: ReturnFactsSnapshot
    fidelity_score: float = 0.0
    fidelity_breakdown: dict[str, float] = Field(default_factory=dict)
    target_sigma_1m_bps: float = 0.0
    target_source: str = "NONE"
    vol_calib_mult: float = 1.0
    t_df: float = 6.0
    vol_persist_1m: float = 0.93
    vol_of_vol: float = 0.32
    jump_rate_per_min: float = 0.003
    sim_jump_count: int = 0
    sim_sign_acf1: float = 0.0
    live_sign_acf1: float = 0.08
    sim_mean_sign_run: float = 0.0
    book_health_ok: bool = True
    empty_book_steps: int = 0
    diagnosis: str = ""


class StylizedFactsResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    refreshed_live: bool = False
    symbols_count: int = 0
    avg_fidelity_score: float = 0.0
    items: list[StylizedFactsItem] = Field(default_factory=list)
    summary: str = ""


class FactorLoadingItem(BaseModel):
    symbol: str
    name: str
    sector: str
    pc1_loading: float = 0.0
    pc2_loading: float = 0.0
    pc3_loading: float = 0.0
    sector_loading: float = 0.0
    systematic_r2: float = 0.0


class CorrelationPairItem(BaseModel):
    symbol_a: str
    name_a: str
    symbol_b: str
    name_b: str
    same_sector: bool = False
    live_corr: float = 0.0
    sim_corr: float = 0.0
    abs_diff: float = 0.0


class CorrelationFidelityResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    factor_source: Literal["PRIOR", "LIVE_PCA"] = "PRIOR"
    aligned_live_minutes: int = 0
    aligned_sim_minutes: int = 0
    symbols_count: int = 0
    explained_var_ratios: list[float] = Field(default_factory=list)
    live_avg_same_sector_corr: float = 0.0
    sim_avg_same_sector_corr: float = 0.0
    live_avg_cross_sector_corr: float = 0.0
    sim_avg_cross_sector_corr: float = 0.0
    matrix_mae: float = 0.0
    fidelity_score: float = 0.0
    top_positive_pairs: list[CorrelationPairItem] = Field(default_factory=list)
    top_seesaw_pairs: list[CorrelationPairItem] = Field(default_factory=list)
    factor_loadings: list[FactorLoadingItem] = Field(default_factory=list)
    summary: str = ""


class IntradayRegimeBucketComparison(BaseModel):
    bucket: str
    live_volume_mult: float = 0.0
    sim_volume_mult: float = 0.0
    live_volatility_mult: float = 0.0
    sim_volatility_mult: float = 0.0
    live_bars: int = 0
    sim_bars: int = 0


class IntradayRegimeProfileResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    symbols_count: int = 0
    current_sim_regime: str = "NORMAL"
    live_mean_lunch_gap_bps: float = 0.0
    sim_mean_lunch_gap_bps: float = 0.0
    volume_curve_mae: float = 0.0
    volatility_curve_mae: float = 0.0
    regime_fidelity_score: float = 0.0
    buckets: list[IntradayRegimeBucketComparison] = Field(default_factory=list)
    summary: str = ""


class SurveillanceViolationEvent(BaseModel):
    event_id: str
    timestamp: float
    time_str: str
    symbol: str
    name: str
    rule_code: Literal[
        "PULL_UP_DUMP",
        "SPOOFING_CANCEL",
        "LIMIT_SEAL_CANCEL",
        "HIGH_FREQ_STORM",
        "TAIL_MANIPULATION",
        "SELF_TRADE_WASH",
        "DOMINANT_FLOW",
    ]
    rule_cn: str
    severity: Literal["MEDIUM", "HIGH", "CRITICAL"] = "HIGH"
    points_added: float
    total_risk_score: float
    enforcement_level: Literal[
        "NORMAL",
        "VERBAL_WARNING",
        "WRITTEN_WARNING",
        "SYMBOL_RESTRICTED",
        "ACCOUNT_RESTRICTED",
    ]
    action_taken: str
    detail: str


class SurveillanceConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    enforcement_enabled: Optional[bool] = None
    strict_mode: Optional[bool] = None
    acknowledge_and_reset: bool = False


class SurveillanceStatusResponse(BaseModel):
    timestamp: float
    cst_time: str
    enabled: bool = True
    enforcement_enabled: bool = True
    strict_mode: bool = False
    risk_score: float = 0.0
    enforcement_level: Literal[
        "NORMAL",
        "VERBAL_WARNING",
        "WRITTEN_WARNING",
        "SYMBOL_RESTRICTED",
        "ACCOUNT_RESTRICTED",
    ] = "NORMAL"
    enforcement_label: str = "正常交易状态"
    key_monitored_symbols: list[str] = Field(default_factory=list)
    restricted_symbols_sec: dict[str, int] = Field(default_factory=dict)
    account_restricted_sec: int = 0
    orders_last_60s: int = 0
    cancels_last_60s: int = 0
    total_violations_count: int = 0
    rule_hit_counts: dict[str, int] = Field(default_factory=dict)
    recent_violations: list[SurveillanceViolationEvent] = Field(default_factory=list)
    summary: str = ""


class OrderbookFidelityItem(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    has_live_continuous: bool = False
    live_spread_bps: float = 0.0
    sim_spread_bps: float = 0.0
    live_top5_rmb: float = 0.0
    sim_top5_rmb: float = 0.0
    depth_ratio: float = 1.0
    live_l1_share_pct: float = 0.0
    sim_l1_share_pct: float = 0.0
    live_depth_slope: float = 0.0
    sim_depth_slope: float = 0.0
    sim_ofi_ema: float = 0.0
    sim_obi_l5: float = 0.0
    sim_ofi_return_corr: float = 0.0
    sim_ofi_samples: int = 0
    sim_order_to_trade_ratio: float = 0.0
    sim_empty_book_steps: int = 0
    fidelity_score: float = 0.0
    diagnosis: str = ""


class OrderbookFidelityResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    symbols_count: int = 0
    live_compared_count: int = 0
    avg_fidelity_score: float = 0.0
    avg_ofi_return_corr: float = 0.0
    avg_order_to_trade_ratio: float = 0.0
    zero_empty_books_pct: float = 100.0
    items: list[OrderbookFidelityItem] = Field(default_factory=list)
    summary: str = ""


class AuctionStateResponse(BaseModel):
    timestamp: float
    symbol: str
    name: str
    sim_time_str: str
    session_phase: SessionPhase
    can_cancel_now: bool
    prev_close: float
    last_price: float
    limit_up: float
    limit_down: float
    prev_day_board_outcome: str = "NORMAL"
    opening_gap_target_pct: float = 0.0
    call_auction: Optional[CallAuctionSnapshot] = None
    magnet_zone: Literal["NONE", "LIMIT_UP_MAGNET", "LIMIT_DOWN_MAGNET"] = "NONE"
    magnet_distance_pct: float = 100.0
    magnet_intensity: float = 0.0
    summary: str = ""


class RealismPillarScore(BaseModel):
    pillar: Literal[
        "L2_ORDERBOOK",
        "STYLIZED_FACTS",
        "TAPE_MICROSTRUCTURE",
        "CROSS_STOCK_CORR",
        "INTRADAY_REGIME",
        "EXCHANGE_INTEGRITY",
    ]
    label_cn: str
    score: float = 0.0
    weight: float = 0.20
    status: Literal["EXCELLENT", "GOOD", "DRIFTING", "CRITICAL"] = "GOOD"
    key_metrics: dict[str, Any] = Field(default_factory=dict)
    diagnosis: str = ""


class RealismScorecardResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    symbols_evaluated: int = 0
    overall_score: float = 0.0
    grade: Literal["S", "A", "B", "C", "D"] = "B"
    pillars: list[RealismPillarScore] = Field(default_factory=list)
    worst_gaps: list[str] = Field(default_factory=list)
    auto_heal_recommended: bool = False
    summary: str = ""


class RealismHealResponse(BaseModel):
    timestamp: float
    cst_time: str
    score_before: float = 0.0
    score_after: float = 0.0
    actions_taken: list[str] = Field(default_factory=list)
    scorecard_after: RealismScorecardResponse
    summary: str = ""


class TapeFidelityItem(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    sim_ticks_count: int = 0
    live_outer_buy_pct: float = 50.0
    sim_outer_buy_pct: float = 50.0
    live_median_lots: int = 0
    sim_median_lots: int = 0
    live_p90_lots: int = 0
    sim_p90_lots: int = 0
    live_big_order_share_pct: float = 0.0
    sim_big_order_share_pct: float = 0.0
    live_sign_acf1: float = 0.0
    sim_sign_acf1: float = 0.0
    sim_mean_sign_run: float = 2.0
    tape_fidelity_score: float = 0.0
    diagnosis: str = ""


class TapeFidelityResponse(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    symbols_count: int = 0
    avg_tape_fidelity_score: float = 0.0
    items: list[TapeFidelityItem] = Field(default_factory=list)
    summary: str = ""


class RealismHistoryPoint(BaseModel):
    timestamp: float
    cst_time: str
    market_session: str
    overall_score: float = 0.0
    grade: Literal["S", "A", "B", "C", "D"] = "B"
    pillar_scores: dict[str, float] = Field(default_factory=dict)
    drifted_depth_symbols: list[str] = Field(default_factory=list)
    auto_healed: bool = False
    trigger_reason: str = ""


class RealismAutoHealConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    drift_threshold_score: Optional[float] = Field(default=None, ge=50.0, le=95.0)
    interval_sec: Optional[float] = Field(default=None, ge=30.0, le=1800.0)


class RealismHistoryResponse(BaseModel):
    timestamp: float
    auto_heal_enabled: bool = True
    drift_threshold_score: float = 78.0
    interval_sec: float = 180.0
    total_auto_heals: int = 0
    last_check_ts: float = 0.0
    last_heal_ts: float = 0.0
    last_auto_heal_summary: str = ""
    samples_count: int = 0
    latest_overall_score: float = 0.0
    avg_session_score: float = 0.0
    points: list[RealismHistoryPoint] = Field(default_factory=list)
    summary: str = ""


class TriggerTacticalPlayRequest(BaseModel):
    symbol: str
    play_type: Literal[
        "NONE",
        "PRESS_ACCUMULATE",
        "SUPPORT_DISTRIBUTE",
        "SHAKEOUT_STOP_HUNT",
        "BULL_TRAP_FAKEOUT",
    ] = "PRESS_ACCUMULATE"
    duration_ticks: int = Field(default=18, ge=4, le=60)


class OrderflowTacticalResponse(BaseModel):
    timestamp: float
    symbol: str
    name: str
    sim_time_str: str
    last_price: float
    whale_regime: str
    market_regime: str
    active_tactical_play: Literal[
        "NONE",
        "PRESS_ACCUMULATE",
        "SUPPORT_DISTRIBUTE",
        "SHAKEOUT_STOP_HUNT",
        "BULL_TRAP_FAKEOUT",
    ] = "NONE"
    tactical_play_cn: str = "常规多空均衡"
    tactical_phase: str = "IDLE"
    tactical_ticks_left: int = 0
    cvd_window_prints: int = 0
    cvd_net_rmb: float = 0.0
    cvd_ratio: float = 0.0
    inst_cvd_rmb: float = 0.0
    retail_cvd_rmb: float = 0.0
    price_change_bps: float = 0.0
    cvd_divergence: Literal[
        "BULLISH_ABSORPTION",
        "BEARISH_DISTRIBUTION",
        "ALIGNED_BULL",
        "ALIGNED_BEAR",
        "NEUTRAL",
    ] = "NEUTRAL"
    divergence_strength: float = 0.0
    spoof_wall_active: bool = False
    spoof_wall_side: Optional[str] = None
    spoof_wall_lots: int = 0
    iceberg_active_side: Optional[str] = None
    iceberg_hidden_lots: int = 0
    iceberg_hidden_ratio: float = 0.0
    chip_support_strength: float = 0.0
    overhead_chip_pressure: float = 0.0
    recent_tactical_events: list[str] = Field(default_factory=list)
    diagnosis: str = ""


class KlineCampaignResponse(BaseModel):
    timestamp: float
    symbol: str
    name: str
    cap_tier: str
    board: str
    limit_pct: float
    last_price: float
    stage: str
    stage_cn: str
    day_in_stage: int
    stage_duration: int
    total_campaign_days: int
    main_force_cost: float
    main_force_pnl_pct: float
    box_low: float
    box_high: float
    ma5: float
    ma10: float
    ma20: float
    ma60: float
    ma_alignment: str
    macd_dif: float = 0.0
    macd_dea: float = 0.0
    macd_hist: float = 0.0
    macd_signal: str = "NEUTRAL"
    boll_bandwidth_pct: float = 10.0
    today_script: str
    today_script_cn: str
    active_setup: str = "NONE"
    active_setup_cn: str = "常规周期推进"
    neckline_price: float = 0.0
    swing_low_price: float = 0.0
    active_gap_status: str = "无未补跳空缺口"
    today_vol_scale: float
    closing_defense_ma: float
    closing_defense_label: str
    closing_defense_triggered: bool = False
    user_position_adv_pct: float = 0.0
    main_force_counterplay_mode: str = "NONE"
    main_force_counterplay_note: str = ""
    detected_patterns: list[str] = Field(default_factory=list)
    kline_craftsmanship_score: float = 0.0
    craft_metrics: dict[str, float] = Field(default_factory=dict)
    recent_campaign_notes: list[str] = Field(default_factory=list)
    summary: str = ""


class SimulateDaysRequest(BaseModel):
    days: int = Field(default=10, ge=1, le=60, description="连续模拟的交易日数量(1~60天)")
    symbols: list[str] = Field(default_factory=list, description="指定标的列表；留空=对全部自选池股票同步执行多日主力画线推演")
    advance_account_day: bool = Field(default=True, description="是否同步推进账户交易日计数并解除T+1")


class SimulateDaysSymbolSummary(BaseModel):
    symbol: str
    name: str
    cap_tier: str
    board: str
    sector: str = ""
    start_price: float
    end_price: float
    total_return_pct: float
    stage_before_cn: str = ""
    stage_after: str
    stage_after_cn: str
    ma_alignment: str
    kline_craftsmanship_score: float
    detected_patterns: list[str] = Field(default_factory=list)
    sim_bars_count: int = 0
    limit_up_days: int = 0
    limit_down_days: int = 0


class TriggeredAlgoSummary(BaseModel):
    task_id: str
    symbol: str
    name: str
    kind: str
    side: str
    trigger_price: float = 0.0
    fill_price: float = 0.0
    filled_qty: int = 0
    trading_day: int = 1
    reason: str = ""


class CorporateCatalystSummary(BaseModel):
    trading_day: int
    sim_date: str = ""
    symbol: str
    name: str
    event_tag: str
    direction: Literal["BULL", "BEAR", "NEUTRAL"] = "NEUTRAL"
    gap_pct: float = 0.0
    day_return_pct: float = 0.0
    volume_mult: float = 1.0
    headline: str = ""


class SimulateDaysEquityPoint(BaseModel):
    day: int
    sim_date: str = ""
    total_equity: float
    equity_pct: float = 0.0
    benchmark_pct: float = 0.0
    alpha_pct: float = 0.0


class SimulateDaysResponse(BaseModel):
    timestamp: float
    days_simulated: int
    trading_day_before: int = 1
    trading_day_after: int
    symbols_count: int
    avg_kline_craftsmanship_score: float
    account_equity_before: float = 0.0
    account_equity_after: float = 0.0
    account_return_pct: float = 0.0
    benchmark_return_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    equity_curve: list[SimulateDaysEquityPoint] = Field(default_factory=list)
    mainline_sector: str = ""
    mainline_phase_cn: str = ""
    stage_transitions: list[str] = Field(default_factory=list)
    triggered_algos: list[TriggeredAlgoSummary] = Field(default_factory=list)
    corporate_catalysts: list[CorporateCatalystSummary] = Field(default_factory=list)
    total_limit_up_hits: int = 0
    total_limit_down_hits: int = 0
    items: list[SimulateDaysSymbolSummary] = Field(default_factory=list)
    summary: str = ""


class MarketKlineAuditResponse(BaseModel):
    timestamp: float
    trading_day: int
    symbols_count: int
    avg_kline_craftsmanship_score: float
    stage_distribution: dict[str, int] = Field(default_factory=dict)
    ma_alignment_distribution: dict[str, int] = Field(default_factory=dict)
    active_setups_count: int = 0
    active_mainline_sector: str = ""
    mainline_phase: str = ""
    mainline_leader_symbol: str = ""
    defensive_counter_sector: str = ""
    items: list[KlineCampaignResponse] = Field(default_factory=list)
    summary: str = ""


class MarketMainlineResponse(BaseModel):
    timestamp: float
    trading_day: int
    active_mainline_sector: str
    mainline_phase: str
    mainline_phase_cn: str
    day_in_theme: int
    theme_duration: int
    mainline_leader_symbol: str
    mainline_leader_name: str = ""
    mainline_sector_peers: list[str] = Field(default_factory=list)
    defensive_counter_sector: str
    rotation_history: list[str] = Field(default_factory=list)
    summary: str = ""


class TacticalScannerItem(BaseModel):
    symbol: str
    name: str
    sector: str = "综合"
    cap_tier: str = "MID"
    last_price: float = 0.0
    change_pct: float = 0.0
    active_tactical_play: str = "NONE"
    tactical_play_cn: str = "常规多空均衡"
    cvd_divergence: str = "NEUTRAL"
    cvd_divergence_cn: str = "量价均衡"
    divergence_strength: float = 0.0
    inst_cvd_rmb: float = 0.0
    retail_cvd_rmb: float = 0.0
    spoof_wall_active: bool = False
    spoof_wall_side: Optional[str] = None
    spoof_wall_lots: int = 0
    iceberg_active_side: Optional[str] = None
    iceberg_hidden_lots: int = 0
    margin_crowding_score: float = 0.0
    margin_crowding_label: str = "正常"
    board_state: str = "NONE"
    attention_score: float = 0.0
    visibility_label: str = "冷门潜伏"
    signal_score: float = 0.0
    signal_tags: list[str] = Field(default_factory=list)


class MarketTacticalScannerResponse(BaseModel):
    timestamp: float
    symbols_scanned: int
    active_playbooks_count: int = 0
    bullish_absorption_count: int = 0
    bearish_distribution_count: int = 0
    spoof_or_iceberg_count: int = 0
    crowded_margin_count: int = 0
    items: list[TacticalScannerItem] = Field(default_factory=list)
    summary: str = ""


class SetCampaignStageRequest(BaseModel):
    symbol: str
    stage: str = Field(..., description="BOX_ACCUMULATION / GOLDEN_PIT_SHAKEOUT / BREAKOUT_RETEST / TREND_MARKUP / HIGH_DISTRIBUTION / DOWNTREND_REPAIR")


class RadarAlertItem(BaseModel):
    id: str
    time_str: str
    symbol: str
    name: str
    sector: str = "综合"
    price: float = 0.0
    change_pct: float = 0.0
    category: Literal["BOARD", "MOMENTUM", "FLOW", "COMPLIANCE"] = "FLOW"
    tag: str
    severity: Literal["UP", "DOWN", "WARN", "INFO"] = "INFO"
    message: str
    rapid_3m_pct: float = 0.0
    volume_ratio: float = 1.0
    seal_amount_yuan: float = 0.0
    priority: float = 0.0


class RadarAlertsResponse(BaseModel):
    timestamp: float
    mode: str
    symbols_scanned: int
    total_alerts: int
    board_count: int = 0
    momentum_count: int = 0
    flow_count: int = 0
    items: list[RadarAlertItem] = Field(default_factory=list)


class ModifyAlgoTaskRequest(BaseModel):
    trigger_price: float = Field(..., gt=0, description="新的触发价格（支持图上拖拽 OCO 止盈/止损/条件单改价）")


TrainerPatternFocus = Literal["ANY", "GOLDEN_PIT", "BREAKOUT_RETEST", "TREND_MARKUP", "HIGH_DISTRIBUTION"]


class TrainerStartRequest(BaseModel):
    mode: Literal["HISTORY_BLIND", "MAINFORCE_SIM"] = "HISTORY_BLIND"
    pattern_focus: TrainerPatternFocus = "ANY"
    symbol: Optional[str] = None
    bars_visible: int = Field(default=42, ge=25, le=60)
    session_days: int = Field(default=20, ge=10, le=40)
    initial_cash: float = Field(default=1_000_000.0, ge=10_000.0, le=100_000_000.0)


class TrainerActionRequest(BaseModel):
    session_id: str
    action: Literal["BUY", "SELL", "HOLD", "FINISH"]
    fraction: float = Field(default=1.0, ge=0.1, le=1.0)


class TrainerBarMarker(BaseModel):
    bar_index: int
    time: str
    side: Literal["BUY", "SELL"]
    price: float
    lots: int
    quantity: int = 0
    realized_pnl: float = 0.0


class TrainerSummaryReport(BaseModel):
    true_symbol: str
    true_name: str
    date_range: str
    grade: Literal["S", "A", "B", "C", "D"]
    strategy_return_pct: float
    benchmark_return_pct: float
    alpha_pct: float
    max_drawdown_pct: float
    trades_count: int
    win_rate_pct: float
    total_fees_rmb: float
    comment: str
    equity_curve_pct: list[float] = Field(default_factory=list)
    benchmark_curve_pct: list[float] = Field(default_factory=list)
    curve_dates: list[str] = Field(default_factory=list)


class TrainerSessionResponse(BaseModel):
    session_id: str
    mode: Literal["HISTORY_BLIND", "MAINFORCE_SIM"]
    pattern_focus: TrainerPatternFocus = "ANY"
    pattern_label: str = "随机全市场"
    display_name: str
    board: str = "MAIN"
    board_label: str
    day_current: int
    day_total: int
    finished: bool
    last_price: float
    cash: float
    position_qty: int
    available_sell_qty: int
    avg_cost: float
    market_value: float
    total_equity: float
    return_pct: float
    benchmark_return_pct: float
    alpha_pct: float
    realized_pnl: float
    bars: list[KlineBar] = Field(default_factory=list)
    markers: list[TrainerBarMarker] = Field(default_factory=list)
    last_message: str = ""
    report: Optional[TrainerSummaryReport] = None


class TrainerHistoryItem(BaseModel):
    session_id: str
    finished_at: float
    mode: Literal["HISTORY_BLIND", "MAINFORCE_SIM"]
    pattern_focus: TrainerPatternFocus = "ANY"
    pattern_label: str = "随机全市场"
    true_symbol: str
    true_name: str
    date_range: str
    grade: Literal["S", "A", "B", "C", "D"]
    strategy_return_pct: float
    benchmark_return_pct: float
    alpha_pct: float
    max_drawdown_pct: float
    trades_count: int
    win_rate_pct: float


class TrainerHistoryResponse(BaseModel):
    total_rounds: int = 0
    avg_return_pct: float = 0.0
    avg_alpha_pct: float = 0.0
    beat_benchmark_rate_pct: float = 0.0
    best_alpha_pct: float = 0.0
    grade_counts: dict[str, int] = Field(default_factory=dict)
    items: list[TrainerHistoryItem] = Field(default_factory=list)
