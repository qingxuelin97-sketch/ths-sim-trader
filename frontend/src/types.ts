export type Side = 'BUY' | 'SELL';

export type OrderType =
  | 'LIMIT'
  | 'ICEBERG'
  | 'BEST_5_IOC'
  | 'BEST_5_LIMIT'
  | 'MARKET_IOC'
  | 'LIMIT_IOC'
  | 'LIMIT_FOK';

export type SessionPhase =
  | 'OPEN_AUCTION_CANCEL'
  | 'OPEN_AUCTION_LOCKED'
  | 'PRE_OPEN_WAIT'
  | 'CONTINUOUS_AM'
  | 'LUNCH_BREAK'
  | 'CONTINUOUS_PM'
  | 'CLOSE_AUCTION_LOCKED'
  | 'AFTER_HOURS_FIXED'
  | 'CLOSED';

export interface QueueOrderItem {
  lots: number;
  shares: number;
  is_user: boolean;
  is_iceberg: boolean;
  agent_type: string;
}

export interface CallAuctionTracePoint {
  time_str: string;
  ref_price: number;
  matched_lots: number;
  unmatched_lots: number;
  unmatched_side: 'BUY' | 'SELL' | 'NONE';
  spoof_active: boolean;
}

export interface CallAuctionSnapshot {
  active: boolean;
  phase: SessionPhase;
  can_cancel: boolean;
  ref_price: number;
  matched_volume_lots: number;
  unmatched_volume_lots: number;
  unmatched_side: 'BUY' | 'SELL' | 'NONE';
  indicative_change_pct?: number;
  spoof_wall_active?: boolean;
  spoof_pulled?: boolean;
  spoof_wall_lots?: number;
  spoof_wall_side?: 'BUY' | 'SELL' | 'NONE';
  auction_stage_label?: string;
  commitment_ramp_mult?: number;
  seconds_to_lock?: number;
  trace?: CallAuctionTracePoint[];
}

export type MarketMode = 'SIM' | 'LIVE';
export type LiquidityProfile = 'DEEP' | 'NORMAL' | 'THIN' | 'CRISIS';
export type ScenarioType =
  | 'NORMAL'
  | 'RALLY_LIMIT_UP'
  | 'CRASH_LIMIT_DOWN'
  | 'BREAK_LIMIT'
  | 'LIQUIDITY_SHOCK';

export type ChartTab =
  | 'intraday'
  | '5d'
  | '1d'
  | '1w'
  | '1M'
  | '1Q'
  | '1Y'
  | '120m'
  | '60m'
  | '30m'
  | '15m'
  | '5m'
  | '1m';

export interface Intraday5DPoint {
  date: string;
  time: string;
  price: number;
  avg_price: number;
  volume_lots: number;
  day_index: number;
}

export interface Intraday5DResponse {
  symbol: string;
  mode: string;
  prev_close: number;
  limit_up: number;
  limit_down: number;
  days: string[];
  points: Intraday5DPoint[];
}

export interface HoveredBarInfo {
  time: string;
  price: number;
  open: number;
  high: number;
  low: number;
  close: number;
  prevClose: number;
  change: number;
  changePct: number;
  volumeLots: number;
  turnover: number;
}

export interface OrderBookLevel {
  price: number;
  volume: number;
  lots: number;
  order_count: number;
  my_volume: number;
  my_queue_ahead: number;
}

export interface OrderBookSnapshot {
  symbol: string;
  mode: MarketMode;
  timestamp: number;
  sim_time_str?: string;
  session_phase?: SessionPhase;
  can_cancel_now?: boolean;
  last_price: number;
  prev_close: number;
  open_price: number;
  high_price: number;
  low_price: number;
  avg_price: number;
  change: number;
  change_pct: number;
  limit_up: number;
  limit_down: number;
  is_limit_up: boolean;
  is_limit_down: boolean;
  seal_amount_yuan?: number;
  seal_lots?: number;
  buy_cage_max?: number;
  sell_cage_min?: number;
  total_volume_shares: number;
  total_volume_lots: number;
  total_turnover: number;
  outer_lots: number;
  inner_lots: number;
  turnover_rate: number;
  volume_ratio: number;
  amplitude_pct: number;
  pe_ttm: number;
  pb: number;
  market_cap_yi: number;
  float_cap_yi?: number;
  asks: OrderBookLevel[];
  bids: OrderBookLevel[];
  ask1_queue?: QueueOrderItem[];
  bid1_queue?: QueueOrderItem[];
  call_auction?: CallAuctionSnapshot | null;
  total_ask_volume: number;
  total_bid_volume: number;
  weibi_pct: number;
  weicha_lots: number;
  spread: number;
  spread_bps: number;
  market_status: string;
  liquidity_profile: LiquidityProfile;
  scenario: ScenarioType;
  ask_exhausted?: boolean;
  bid_exhausted?: boolean;
  ask_supply_pct?: number;
  bid_supply_pct?: number;
  market_regime?: string;
  last_game_event?: string;
  margin_crowding_score?: number;
  margin_crowding_label?: string;
  limit_queue_fill_prob_pct?: number | null;
  limit_queue_advice?: string;
  board_state?: string;
  broken_board_count?: number;
  seal_delta_lots_per_min?: number;
  seal_trace?: Array<{
    time_str: string;
    price: number;
    seal_lots: number;
    seal_amount_yuan: number;
    delta_lots_per_min: number;
    board_state: string;
    event_tag: string;
  }>;
}

export interface WatchlistItem {
  symbol: string;
  code: string;
  name: string;
  board: string;
  sector?: string;
  limit_pct: number;
  last_price: number;
  prev_close: number;
  change: number;
  change_pct: number;
  is_limit_up: boolean;
  is_limit_down: boolean;
  total_volume_lots: number;
  total_turnover: number;
  weibi_pct: number;
  best_ask_lots: number;
  best_bid_lots: number;
  liquidity_profile: LiquidityProfile;
  scenario: ScenarioType;
  campaign_stage?: string;
  campaign_stage_cn?: string;
  active_setup_cn?: string;
}

export interface TickTrade {
  seq: number;
  symbol: string;
  time_str: string;
  timestamp: number;
  price: number;
  quantity: number;
  lots: number;
  side: 'B' | 'S' | 'N';
  is_big: boolean;
  involves_user: boolean;
  user_side?: 'BUY' | 'SELL' | null;
  user_lots?: number;
  event_tag?: string | null;
}

export interface IntradayPoint {
  time_str: string;
  price: number;
  avg_price: number;
  volume_lots: number;
  turnover: number;
}

export interface KlineBar {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume_lots: number;
  turnover: number;
  event_tag?: string | null;
  event_detail?: string | null;
}

export interface FinancialPeriodItem {
  report_date: string;
  report_name: string;
  revenue: number | null;
  revenue_yoy_pct: number | null;
  revenue_qoq_pct?: number | null;
  net_profit: number | null;
  net_profit_yoy_pct: number | null;
  net_profit_qoq_pct?: number | null;
  deducted_net_profit: number | null;
  deducted_net_profit_yoy_pct: number | null;
  eps: number | null;
  bps: number | null;
  ocf_per_share: number | null;
  roe_pct: number | null;
  gross_margin_pct: number | null;
  net_margin_pct: number | null;
  debt_ratio_pct: number | null;
  current_ratio: number | null;
  quick_ratio: number | null;
}

export interface DividendRecord {
  report_date: string;
  plan_profile: string;
  record_date: string;
  ex_dividend_date: string;
  pretax_bonus_rmb: number | null;
  bonus_share_ratio: number | null;
  progress: string;
}

export interface BalanceCashflowSnapshot {
  report_date: string;
  total_assets: number | null;
  total_liabilities: number | null;
  total_equity: number | null;
  monetary_funds: number | null;
  inventory: number | null;
  accounts_receivable: number | null;
  operating_cashflow: number | null;
  investing_cashflow: number | null;
  financing_cashflow: number | null;
  net_cash_change: number | null;
}

export interface BusinessSegmentItem {
  name: string;
  revenue: number | null;
  ratio_pct: number | null;
  gross_margin_pct: number | null;
}

export interface CompanyProfile {
  org_name: string;
  industry: string;
  csrc_industry: string;
  security_type: string;
  province: string;
  chairman: string;
  listing_date: string;
  employees: number | null;
  profile: string;
  business_scope: string;
}

export interface FinancialHealthSummary {
  report_date: string;
  dupont_net_margin_pct: number | null;
  dupont_asset_turnover: number | null;
  dupont_equity_multiplier: number | null;
  dupont_roe_implied_pct: number | null;
  ocf_to_net_profit_ratio: number | null;
  cash_to_debt_ratio: number | null;
  quality_score: number;
  quality_grade: string;
  highlights: string[];
  risk_flags: string[];
}

export interface CompanyFinancialsResponse {
  symbol: string;
  code: string;
  name: string;
  source: string;
  updated_at: number;
  last_price: number;
  pe_ttm: number;
  pb: number;
  market_cap_yi: number;
  float_cap_yi: number;
  dividend_yield_ttm_pct?: number | null;
  latest_report_name: string;
  profile: CompanyProfile;
  reports: FinancialPeriodItem[];
  single_quarter_reports?: FinancialPeriodItem[];
  annual_reports: FinancialPeriodItem[];
  statements: BalanceCashflowSnapshot[];
  business_segments: BusinessSegmentItem[];
  dividends?: DividendRecord[];
  health_summary?: FinancialHealthSummary | null;
}

export interface LimitPoolStock {
  symbol: string;
  code: string;
  name: string;
  price: number;
  change_pct: number;
  turnover_yi: number;
  turnover_rate_pct: number;
  limit_streak: number;
  first_seal_time: string;
  industry: string;
}

export interface MarketBreadthSnapshot {
  trade_date: string;
  limit_up_count: number;
  limit_down_count: number;
  max_streak: number;
  limit_up_pool: LimitPoolStock[];
  limit_down_pool: LimitPoolStock[];
  updated_at: number;
  source: string;
}

export interface FillRecord {
  fill_id: string;
  order_id: string;
  symbol: string;
  name: string;
  side: Side;
  price: number;
  quantity: number;
  lots: number;
  amount: number;
  commission: number;
  stamp_duty: number;
  transfer_fee: number;
  total_fee: number;
  timestamp: number;
  time_str: string;
  sim_date?: string;
  sim_time?: string;
  role: 'TAKER' | 'MAKER';
  source: string;
}

export interface OrderRecord {
  order_id: string;
  symbol: string;
  name: string;
  side: Side;
  order_type: OrderType;
  price: number;
  quantity: number;
  filled_quantity: number;
  remaining_quantity: number;
  avg_fill_price: number;
  status: 'NEW' | 'OPEN' | 'PARTIALLY_FILLED' | 'FILLED' | 'CANCELLED' | 'REJECTED';
  created_at: number;
  updated_at: number;
  time_str: string;
  source: string;
  reason: string;
  reject_reason: string;
  liquidity_note: string;
  queue_ahead: number;
  initial_queue_ahead: number;
  frozen_cash: number;
  total_commission: number;
  total_stamp_duty: number;
  total_transfer_fee: number;
  benchmark_price: number;
  slippage_bps: number;
  slippage_cost: number;
}

export interface PositionItem {
  symbol: string;
  name: string;
  total_qty: number;
  available_qty: number;
  today_bought_qty: number;
  frozen_sell_qty: number;
  avg_cost: number;
  last_price: number;
  market_value: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  realized_pnl: number;
}

export interface EquityCurvePoint {
  time_str: string;
  equity: number;
  pnl_pct: number;
}

export interface LiveNewsItem {
  id: string;
  time_str: string;
  title: string;
  summary: string;
  important: boolean;
  source: string;
  symbols: string[];
}

export interface AlgoTaskRecord {
  task_id: string;
  kind:
    | 'CONDITIONAL'
    | 'TWAP'
    | 'POV'
    | 'VWAP'
    | 'TRAILING_STOP'
    | 'SNIPER'
    | 'GRID'
    | 'PAIRS_TRIGGER'
    | 'BOARD_SNIPER';
  symbol: string;
  name: string;
  side: Side;
  status: 'ACTIVE' | 'COMPLETED' | 'CANCELLED' | 'FAILED';
  trigger_op?: 'GTE' | 'LTE' | null;
  trigger_price?: number | null;
  oco_group_id?: string | null;
  participation_rate_pct?: number | null;
  max_slice_lots?: number;
  trail_pct?: number | null;
  extreme_price?: number | null;
  grid_lower?: number | null;
  grid_upper?: number | null;
  grid_step?: number | null;
  grid_anchor_price?: number | null;
  shares_per_grid?: number;
  board_sniper_mode?: 'SWEEP_BOARD' | 'RESEAL_SNIPER' | null;
  board_max_ask_lots?: number;
  vwap_profile?: string | null;
  order_type: OrderType;
  limit_price?: number | null;
  total_quantity: number;
  executed_quantity: number;
  slices_total: number;
  slices_done: number;
  interval_sec: number;
  created_at: number;
  time_str: string;
  source: string;
  note: string;
  last_message: string;
  child_order_ids: string[];
}

export interface AccountSnapshot {
  initial_cash: number;
  available_cash: number;
  frozen_cash: number;
  market_value: number;
  total_equity: number;
  total_pnl: number;
  total_pnl_pct: number;
  day_pnl: number;
  day_pnl_pct: number;
  realized_pnl?: number;
  win_rate_pct?: number;
  closed_trades?: number;
  max_drawdown_pct?: number;
  profit_factor?: number;
  total_fees_paid: number;
  total_slippage_cost: number;
  trade_count: number;
  trading_day: number;
  t_plus_1_enabled: boolean;
  margin_enabled?: boolean;
  max_leverage?: number;
  margin_buying_power?: number;
  margin_debt?: number;
  positions: PositionItem[];
  equity_curve?: EquityCurvePoint[];
}

export interface CashFlowItem {
  id: string;
  time_str: string;
  timestamp: number;
  symbol: string;
  action: string;
  amount: number;
  fee: number;
  balance_after: number;
  note: string;
}

export interface ModelLogItem {
  id: string;
  timestamp: number;
  time_str: string;
  source: string;
  action: string;
  symbol: string;
  detail: string;
  status: string;
  requested_qty: number;
  filled_qty: number;
  slippage_bps: number;
}

export interface OrderPreviewResponse {
  symbol: string;
  side: Side;
  order_type: OrderType;
  requested_qty: number;
  price: number;
  can_submit: boolean;
  reject_reason: string;
  immediate_fill_qty: number;
  unfilled_qty: number;
  resting_qty: number;
  cancelled_qty: number;
  est_avg_fill_price: number;
  est_worst_fill_price: number;
  est_slippage_bps: number;
  est_amount: number;
  est_fee: number;
  est_queue_ahead: number;
  available_opposing_qty: number;
  liquidity_warning: string;
  surveillance_risk_level?: 'SAFE' | 'CAUTION' | 'HIGH' | 'BLOCKED';
  surveillance_warning?: string;
  recommend_algo?: boolean;
  level_breakdown: Array<{
    price: number;
    filled_qty: number;
    filled_lots: number;
    level_total_qty: number;
    depleted: boolean;
  }>;
}

export interface SystemStatus {
  mode: MarketMode;
  paused: boolean;
  speed: number;
  active_symbol: string;
  live_connected: boolean;
  cn_market_status: string;
  allow_live_after_hours: boolean;
  t_plus_1_enabled: boolean;
  price_cage_enabled?: boolean;
  risk_enabled?: boolean;
  max_single_position_pct?: number;
  max_daily_loss_pct?: number;
  latency_ms?: number;
  trading_day: number;
  demo_bot_enabled: boolean;
  demo_bot_symbol: string;
}

export interface SearchResult {
  symbol: string;
  code: string;
  name: string;
  market: string;
  pinyin: string;
  type: string;
}

export interface IndexQuote {
  symbol: string;
  name: string;
  last_price: number;
  prev_close: number;
  high_price?: number;
  low_price?: number;
  total_turnover?: number;
  change: number;
  change_pct: number;
}

export interface ArenaBotStatus {
  bot_id: string;
  name: string;
  style_tag: string;
  description: string;
  is_human: boolean;
  enabled: boolean;
  total_equity: number;
  available_cash: number;
  total_pnl: number;
  total_pnl_pct: number;
  realized_pnl: number;
  win_rate_pct: number;
  max_drawdown_pct: number;
  trade_count: number;
  avg_slippage_bps: number;
  total_fees_paid: number;
  holdings_summary: string;
  last_signal: string;
  last_action_time: string;
  aggressiveness?: number;
  max_position_pct?: number;
  focus_symbol?: string | null;
}

export interface ArenaStatusResponse {
  any_enabled: boolean;
  bots: ArenaBotStatus[];
}

export interface ArenaHistoryPoint {
  time_str: string;
  timestamp: number;
  equities: Record<string, number>;
  pnl_pcts: Record<string, number>;
}

export interface ArenaHistoryResponse {
  points: ArenaHistoryPoint[];
}

export interface CapitalFlowDay {
  date: string;
  main_net: number;
  super_large_net: number;
  large_net: number;
  medium_net: number;
  small_net: number;
  main_net_pct: number;
  super_large_pct: number;
  large_pct: number;
  medium_pct: number;
  small_pct: number;
  close_price: number;
  change_pct: number;
}

export interface CapitalFlowResponse {
  symbol: string;
  code: string;
  name: string;
  source: string;
  updated_at: number;
  main_net_5d: number;
  latest: CapitalFlowDay | null;
  history: CapitalFlowDay[];
}

export interface MarginDayRecord {
  date: string;
  rz_balance: number;
  rz_buy: number;
  rz_repay: number;
  rz_net: number;
  rq_balance: number;
  rq_volume: number;
  rzrq_balance: number;
  rz_float_ratio_pct: number | null;
}

export interface DragonTigerSeat {
  dept_name: string;
  buy_amt: number;
  sell_amt: number;
  net_amt: number;
  is_institution: boolean;
}

export interface DragonTigerRecord {
  trade_date: string;
  close_price: number;
  change_pct: number;
  explanation: string;
  net_amt: number;
  buy_amt: number;
  sell_amt: number;
  buy_seats: DragonTigerSeat[];
  sell_seats: DragonTigerSeat[];
}

export interface MarginAndLhbResponse {
  symbol: string;
  code: string;
  name: string;
  updated_at: number;
  source: string;
  margin_history: MarginDayRecord[];
  dragon_tiger: DragonTigerRecord[];
}

export type BacktestStrategy =
  | 'MA_CROSS'
  | 'MACD_CROSS'
  | 'KDJ_OVERSOLD'
  | 'BOLL_MEANREV'
  | 'RSI_MEANREV'
  | 'VOLUME_BREAKOUT';

export interface BacktestPoint {
  date: string;
  close: number;
  strategy_equity: number;
  benchmark_equity: number;
  signal: 'BUY' | 'SELL' | null;
}

export interface BacktestTrade {
  entry_date: string;
  entry_price: number;
  exit_date: string;
  exit_price: number;
  quantity: number;
  pnl: number;
  pnl_pct: number;
  holding_bars: number;
  reason: string;
}

export interface BacktestResponse {
  symbol: string;
  name: string;
  strategy: BacktestStrategy;
  strategy_name: string;
  period: string;
  bars_count: number;
  start_date: string;
  end_date: string;
  initial_cash: number;
  final_equity: number;
  total_return_pct: number;
  benchmark_return_pct: number;
  alpha_pct: number;
  annualized_return_pct: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  sortino_ratio?: number;
  calmar_ratio?: number;
  profit_factor?: number;
  avg_holding_bars?: number;
  win_rate_pct: number;
  total_trades: number;
  total_fees_paid: number;
  avg_impact_slippage_bps?: number;
  total_impact_cost_rmb?: number;
  max_bar_participation_pct_seen?: number;
  params_used?: Record<string, number>;
  curve: BacktestPoint[];
  trades: BacktestTrade[];
}

// ==================== Main-Force K-Line Campaign & Multi-Day Simulation ====================
export interface KlineCampaignResponse {
  timestamp: number;
  symbol: string;
  name: string;
  cap_tier: string;
  board: string;
  limit_pct: number;
  last_price: number;
  stage: string;
  stage_cn: string;
  day_in_stage: number;
  stage_duration: number;
  total_campaign_days: number;
  main_force_cost: number;
  main_force_pnl_pct: number;
  box_low: number;
  box_high: number;
  ma5: number;
  ma10: number;
  ma20: number;
  ma60: number;
  ma_alignment: string;
  macd_dif: number;
  macd_dea: number;
  macd_hist: number;
  macd_signal: string;
  boll_bandwidth_pct: number;
  today_script: string;
  today_script_cn: string;
  active_setup: string;
  active_setup_cn: string;
  neckline_price: number;
  swing_low_price: number;
  active_gap_status: string;
  today_vol_scale: number;
  closing_defense_ma: number;
  closing_defense_label: string;
  closing_defense_triggered: boolean;
  user_position_adv_pct: number;
  main_force_counterplay_mode: string;
  main_force_counterplay_note: string;
  detected_patterns: string[];
  kline_craftsmanship_score: number;
  craft_metrics: Record<string, number>;
  recent_campaign_notes: string[];
  summary: string;
}

export interface SimulateDaysSymbolSummary {
  symbol: string;
  name: string;
  cap_tier: string;
  board: string;
  sector?: string;
  start_price: number;
  end_price: number;
  total_return_pct: number;
  stage_before_cn?: string;
  stage_after: string;
  stage_after_cn: string;
  ma_alignment: string;
  kline_craftsmanship_score: number;
  detected_patterns: string[];
  sim_bars_count: number;
  limit_up_days?: number;
  limit_down_days?: number;
}

export interface TriggeredAlgoSummary {
  task_id: string;
  symbol: string;
  name: string;
  kind: string;
  side: string;
  trigger_price: number;
  fill_price: number;
  filled_qty: number;
  trading_day: number;
  reason: string;
}

export interface CorporateCatalystSummary {
  trading_day: number;
  sim_date: string;
  symbol: string;
  name: string;
  event_tag: string;
  direction: 'BULL' | 'BEAR' | 'NEUTRAL';
  gap_pct: number;
  day_return_pct: number;
  volume_mult: number;
  headline: string;
}

export interface SimulateDaysEquityPoint {
  day: number;
  sim_date?: string;
  total_equity: number;
  equity_pct: number;
  benchmark_pct: number;
  alpha_pct: number;
}

export interface SimulateDaysResponse {
  timestamp: number;
  days_simulated: number;
  trading_day_before?: number;
  trading_day_after: number;
  symbols_count: number;
  avg_kline_craftsmanship_score: number;
  account_equity_before?: number;
  account_equity_after?: number;
  account_return_pct?: number;
  benchmark_return_pct?: number;
  max_drawdown_pct?: number;
  equity_curve?: SimulateDaysEquityPoint[];
  mainline_sector?: string;
  mainline_phase_cn?: string;
  stage_transitions?: string[];
  triggered_algos?: TriggeredAlgoSummary[];
  corporate_catalysts?: CorporateCatalystSummary[];
  total_limit_up_hits?: number;
  total_limit_down_hits?: number;
  items: SimulateDaysSymbolSummary[];
  summary: string;
}

export interface MarketKlineAuditResponse {
  timestamp: number;
  trading_day: number;
  symbols_count: number;
  avg_kline_craftsmanship_score: number;
  stage_distribution: Record<string, number>;
  ma_alignment_distribution?: Record<string, number>;
  active_setups_count: number;
  active_mainline_sector: string;
  mainline_phase: string;
  mainline_leader_symbol: string;
  defensive_counter_sector: string;
  items: KlineCampaignResponse[];
  summary: string;
}

export interface MarketMainlineResponse {
  timestamp: number;
  trading_day: number;
  active_mainline_sector: string;
  mainline_phase: string;
  mainline_phase_cn: string;
  day_in_theme: number;
  theme_duration: number;
  mainline_leader_symbol: string;
  mainline_leader_name: string;
  mainline_sector_peers: string[];
  defensive_counter_sector: string;
  rotation_history: string[];
  summary: string;
}

// ==================== Intraday Tactical Orderflow, Auction, Catalyst, CYQ, Sim LHB ====================
export type TacticalPlayType =
  | 'NONE'
  | 'PRESS_ACCUMULATE'
  | 'SUPPORT_DISTRIBUTE'
  | 'SHAKEOUT_STOP_HUNT'
  | 'BULL_TRAP_FAKEOUT';

export interface OrderflowTacticalResponse {
  timestamp: number;
  symbol: string;
  name: string;
  sim_time_str: string;
  last_price: number;
  whale_regime: string;
  market_regime: string;
  active_tactical_play: TacticalPlayType;
  tactical_play_cn: string;
  tactical_phase: string;
  tactical_ticks_left: number;
  cvd_window_prints: number;
  cvd_net_rmb: number;
  cvd_ratio: number;
  inst_cvd_rmb: number;
  retail_cvd_rmb: number;
  price_change_bps: number;
  cvd_divergence:
    | 'BULLISH_ABSORPTION'
    | 'BEARISH_DISTRIBUTION'
    | 'ALIGNED_BULL'
    | 'ALIGNED_BEAR'
    | 'NEUTRAL';
  divergence_strength: number;
  spoof_wall_active: boolean;
  spoof_wall_side?: string | null;
  spoof_wall_lots: number;
  iceberg_active_side?: string | null;
  iceberg_hidden_lots: number;
  iceberg_hidden_ratio: number;
  chip_support_strength: number;
  overhead_chip_pressure: number;
  recent_tactical_events: string[];
  diagnosis: string;
}

export interface AuctionStateResponse {
  timestamp: number;
  symbol: string;
  name: string;
  sim_time_str: string;
  session_phase: SessionPhase;
  can_cancel_now: boolean;
  prev_close: number;
  last_price: number;
  limit_up: number;
  limit_down: number;
  prev_day_board_outcome: string;
  opening_gap_target_pct: number;
  call_auction?: CallAuctionSnapshot | null;
  magnet_zone: 'NONE' | 'LIMIT_UP_MAGNET' | 'LIMIT_DOWN_MAGNET';
  magnet_distance_pct: number;
  magnet_intensity: number;
  summary: string;
}

export type CatalystType =
  | 'EARNINGS_BEAT'
  | 'POLICY_TAILWIND'
  | 'MAJOR_CONTRACT'
  | 'REGULATORY_INQUIRY'
  | 'SHAREHOLDER_REDUCE'
  | 'EARNINGS_MISS';

export interface CatalystShockResponse {
  symbol: string;
  name: string;
  catalyst_type: string;
  headline: string;
  direction: 'BULL' | 'BEAR';
  fair_value_shift_pct: number;
  attention_before: number;
  attention_after: number;
  retail_entry_rate_mult: number;
  affected_sector_peers: string[];
  summary: string;
}

export interface ChipBinItem {
  price: number;
  pct: number;
  is_profit: boolean;
}

export interface ChipProfileResponse {
  symbol: string;
  name: string;
  timestamp: number;
  last_price: number;
  bars_used: number;
  profit_ratio_pct: number;
  trapped_ratio_pct: number;
  avg_cost: number;
  peak_cost: number;
  cost_low_90: number;
  cost_high_90: number;
  concentration_90_pct: number;
  cost_low_70: number;
  cost_high_70: number;
  concentration_70_pct: number;
  support_level: number;
  resistance_level: number;
  chip_regime: string;
  bins: ChipBinItem[];
}

export interface SimLhbSeatItem {
  rank: number;
  seat_name: string;
  seat_type: string;
  seat_alias?: string;
  seat_style_tag?: string;
  next_day_premium_hint?: string;
  buy_rmb: number;
  sell_rmb: number;
  net_rmb: number;
  buy_pct_of_turnover: number;
  sell_pct_of_turnover: number;
  is_user: boolean;
}

export interface SimLhbHistoryEntry {
  trading_date: string;
  change_pct: number;
  qualified: boolean;
  top_buyer_alias: string;
  top_buyer_seat: string;
  top_buyer_net_rmb: number;
  hotmoney_net_rmb: number;
  institutional_net_rmb: number;
  retail_net_rmb: number;
  user_net_rmb: number;
}

export interface SimLhbResponse {
  symbol: string;
  name: string;
  trading_date: string;
  last_price: number;
  change_pct: number;
  amplitude_pct: number;
  turnover_rate_pct: number;
  total_turnover_rmb: number;
  qualified_for_lhb: boolean;
  qualify_reasons: string[];
  top_buyers: SimLhbSeatItem[];
  top_sellers: SimLhbSeatItem[];
  user_buy_rank?: number | null;
  user_sell_rank?: number | null;
  user_buy_rmb: number;
  user_sell_rmb: number;
  user_net_rmb: number;
  hotmoney_net_rmb: number;
  institutional_net_rmb: number;
  retail_net_rmb: number;
  recent_history?: SimLhbHistoryEntry[];
  summary: string;
}

// ==================== Exchange Manipulation Surveillance ====================
export interface SurveillanceViolationEvent {
  event_id: string;
  timestamp: number;
  time_str: string;
  symbol: string;
  name: string;
  rule_code: string;
  rule_cn: string;
  severity: 'MEDIUM' | 'HIGH' | 'CRITICAL';
  points_added: number;
  total_risk_score: number;
  enforcement_level: string;
  action_taken: string;
  detail: string;
}

export interface SurveillanceStatusResponse {
  timestamp: number;
  cst_time: string;
  enabled: boolean;
  enforcement_enabled: boolean;
  strict_mode: boolean;
  risk_score: number;
  enforcement_level:
    | 'NORMAL'
    | 'VERBAL_WARNING'
    | 'WRITTEN_WARNING'
    | 'SYMBOL_RESTRICTED'
    | 'ACCOUNT_RESTRICTED';
  enforcement_label: string;
  key_monitored_symbols: string[];
  restricted_symbols_sec: Record<string, number>;
  account_restricted_sec: number;
  orders_last_60s: number;
  cancels_last_60s: number;
  total_violations_count?: number;
  rule_hit_counts?: Record<string, number>;
  recent_violations: SurveillanceViolationEvent[];
  summary: string;
}

// ==================== 6-Pillar Realism Scorecard, Self-Healer, History, L2 & Tape Fidelity ====================
export interface RealismPillarScore {
  pillar: string;
  label_cn: string;
  score: number;
  weight: number;
  status: 'EXCELLENT' | 'GOOD' | 'DRIFTING' | 'CRITICAL';
  key_metrics: Record<string, any>;
  diagnosis: string;
}

export interface RealismScorecardResponse {
  timestamp: number;
  cst_time: string;
  market_session: string;
  symbols_evaluated: number;
  overall_score: number;
  grade: 'S' | 'A' | 'B' | 'C' | 'D';
  pillars: RealismPillarScore[];
  worst_gaps: string[];
  auto_heal_recommended: boolean;
  summary: string;
}

export interface RealismHealResponse {
  timestamp: number;
  cst_time: string;
  score_before: number;
  score_after: number;
  actions_taken: string[];
  scorecard_after: RealismScorecardResponse;
  summary: string;
}

export interface RealismHistoryPoint {
  timestamp: number;
  cst_time: string;
  market_session: string;
  overall_score: number;
  grade: 'S' | 'A' | 'B' | 'C' | 'D';
  pillar_scores: Record<string, number>;
  drifted_depth_symbols: string[];
  auto_healed: boolean;
  trigger_reason: string;
}

export interface RealismHistoryResponse {
  timestamp: number;
  auto_heal_enabled: boolean;
  drift_threshold_score: number;
  interval_sec: number;
  total_auto_heals: number;
  last_check_ts: number;
  last_heal_ts: number;
  last_auto_heal_summary: string;
  samples_count: number;
  latest_overall_score: number;
  avg_session_score: number;
  points: RealismHistoryPoint[];
  summary: string;
}

export interface CorporateActionPreviewResponse {
  symbol: string;
  name: string;
  has_position: boolean;
  preview_shares: number;
  held_shares_after: number;
  pre_ex_price: number;
  ex_ref_price: number;
  ex_gap_pct: number;
  new_limit_up: number;
  new_limit_down: number;
  adj_factor: number;
  tax_rate_pct: number;
  dividend_yield_pct: number;
  gross_dividend_rmb: number;
  dividend_tax_rmb: number;
  net_dividend_rmb: number;
  bonus_shares_added: number;
  avg_cost_before: number;
  avg_cost_after: number;
  note: string;
}

export interface OrderbookFidelityItem {
  symbol: string;
  name: string;
  cap_tier: string;
  has_live_continuous: boolean;
  live_spread_bps: number;
  sim_spread_bps: number;
  live_top5_rmb: number;
  sim_top5_rmb: number;
  depth_ratio: number;
  live_l1_share_pct: number;
  sim_l1_share_pct: number;
  sim_ofi_return_corr: number;
  sim_order_to_trade_ratio: number;
  sim_empty_book_steps: number;
  fidelity_score: number;
  diagnosis: string;
}

export interface OrderbookFidelityResponse {
  timestamp: number;
  cst_time: string;
  market_session: string;
  symbols_count: number;
  live_compared_count: number;
  avg_fidelity_score: number;
  avg_ofi_return_corr: number;
  avg_order_to_trade_ratio: number;
  zero_empty_books_pct: number;
  items: OrderbookFidelityItem[];
  summary: string;
}

export interface TapeFidelityItem {
  symbol: string;
  name: string;
  cap_tier: string;
  sim_ticks_count: number;
  live_outer_buy_pct: number;
  sim_outer_buy_pct: number;
  live_median_lots: number;
  sim_median_lots: number;
  live_p90_lots: number;
  sim_p90_lots: number;
  live_big_order_share_pct: number;
  sim_big_order_share_pct: number;
  live_sign_acf1: number;
  sim_sign_acf1: number;
  tape_fidelity_score: number;
  diagnosis: string;
}

export interface TapeFidelityResponse {
  timestamp: number;
  cst_time: string;
  market_session: string;
  symbols_count: number;
  avg_tape_fidelity_score: number;
  items: TapeFidelityItem[];
  summary: string;
}

// ==================== Shortline Radar, Emotion Cycle, Impact Matrix ====================
export interface ShortlineRadarEvent {
  event_id: string;
  symbol: string;
  name: string;
  cap_tier: string;
  time_str: string;
  timestamp: number;
  event_type: string;
  label_cn: string;
  direction: 'BULL' | 'BEAR' | 'NEUTRAL';
  price: number;
  change_pct: number;
  amount_rmb: number;
  detail: string;
}

export interface ShortlineRadarResponse {
  timestamp: number;
  total_count: number;
  events: ShortlineRadarEvent[];
}

export interface EmotionCycleResponse {
  timestamp: number;
  emotion_score: number;
  cycle_stage: string;
  cycle_cn: string;
  live_limit_up_count: number;
  live_limit_down_count: number;
  live_max_streak: number;
  sim_sealed_up_count: number;
  sim_broken_board_count: number;
  sim_big_noodle_count: number;
  sim_seal_success_rate_pct: number;
  avg_attention_score: number;
  avg_retail_entry_mult: number;
  suggested_position_cap_pct: number;
  strategy_playbook: string;
  summary: string;
}

export interface ImpactMatrixRow {
  symbol: string;
  name: string;
  cap_tier: string;
  float_cap_yi: number;
  adv_20d_rmb: number;
  real_trades_per_min: number;
  tick_lots_median: number;
  retail_trade_share_pct: number;
  last_price: number;
  band_1pct_rmb: number;
  ask5_rmb: number;
  bid5_rmb: number;
  test_quantity: number;
  buy_fill_pct: number;
  buy_slippage_bps: number;
  buy_exhausts_book: boolean;
  sell_fill_pct: number;
  sell_slippage_bps: number;
  sell_exhausts_book: boolean;
  attention_score: number;
  retail_entry_rate_mult: number;
}

export interface ImpactTierSummary {
  cap_tier: string;
  tier_label_cn: string;
  stock_count: number;
  avg_band_1pct_rmb: number;
  avg_bid5_rmb: number;
  avg_ask5_rmb: number;
  avg_buy_slippage_bps: number;
  avg_sell_slippage_bps: number;
  avg_buy_fill_pct: number;
  avg_sell_fill_pct: number;
  exhaustion_count: number;
}

export interface ImpactMatrixResponse {
  timestamp: number;
  order_rmb: number;
  rows: ImpactMatrixRow[];
  tier_summary?: ImpactTierSummary[];
  summary: string;
}

// ==================== Margin & Shorting, Sub-Accounts, Stress Test, Circuit Breaker, TCA, Replay ====================
export interface MarginStatusResponse {
  margin_enabled: boolean;
  max_leverage: number;
  annual_rate_pct: number;
  total_assets: number;
  cash_balance: number;
  market_value: number;
  margin_debt: number;
  accrued_interest: number;
  short_market_value: number;
  short_proceeds_frozen: number;
  short_annual_rate_pct: number;
  total_liability: number;
  net_equity: number;
  maintenance_ratio_pct?: number | null;
  margin_buying_power: number;
  risk_status: 'SAFE' | 'WARNING_140' | 'LIQUIDATION_130';
}

export interface ShortPositionItem {
  symbol: string;
  name: string;
  short_qty: number;
  avg_short_price: number;
  last_price: number;
  short_market_value: number;
  frozen_proceeds_rmb: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  realized_pnl: number;
}

export interface ShortBookResponse {
  margin_enabled: boolean;
  short_annual_rate_pct: number;
  total_short_market_value: number;
  total_frozen_proceeds_rmb: number;
  total_unrealized_short_pnl: number;
  positions: ShortPositionItem[];
}

export interface SubAccountSummary {
  account_id: string;
  label: string;
  is_active: boolean;
  initial_cash: number;
  available_cash: number;
  market_value: number;
  total_equity: number;
  total_pnl: number;
  total_pnl_pct: number;
  realized_pnl: number;
  win_rate_pct: number;
  max_drawdown_pct: number;
  trade_count: number;
  positions_count: number;
  margin_debt: number;
  trading_day: number;
}

export interface SubAccountsListResponse {
  active_account_id: string;
  accounts: SubAccountSummary[];
}

export interface StressScenarioResult {
  scenario_name: string;
  market_shock_pct: number;
  projected_pnl_rmb: number;
  projected_pnl_pct: number;
  projected_net_equity: number;
  projected_maintenance_ratio_pct?: number | null;
  triggers_margin_call: boolean;
}

export interface PortfolioStressTestResponse {
  timestamp: number;
  net_equity: number;
  gross_exposure_rmb: number;
  gross_exposure_pct: number;
  portfolio_beta_csi300: number;
  portfolio_vol_ann_pct: number;
  var_95_1d_pct: number;
  var_95_1d_rmb: number;
  var_99_1d_pct: number;
  var_99_1d_rmb: number;
  cvar_95_1d_pct: number;
  cvar_95_1d_rmb: number;
  concentration_hhi: number;
  top1_weight_pct: number;
  instant_liquidation_slippage_rmb: number;
  unfillable_illiquid_rmb: number;
  sector_weights_pct: Record<string, number>;
  scenarios: StressScenarioResult[];
}

export interface CircuitBreakerStatusResponse {
  enabled: boolean;
  tripped: boolean;
  kill_switch_active: boolean;
  trip_reason: string;
  max_drawdown_pct: number;
  max_daily_loss_pct: number;
  max_orders_per_minute: number;
  auto_cancel_open_on_trip?: boolean;
  auto_pause_algos_on_trip?: boolean;
  current_drawdown_pct: number;
  current_day_pnl_pct: number;
  orders_last_60s: number;
  summary: string;
}

export interface AccountTcaResponse {
  timestamp: number;
  total_orders: number;
  filled_orders: number;
  rejected_orders: number;
  fill_rate_pct: number;
  total_filled_notional: number;
  maker_ratio_pct: number;
  taker_ratio_pct: number;
  auction_ratio_pct: number;
  vwap_slippage_bps: number;
  fee_drag_bps: number;
  total_implementation_shortfall_bps: number;
  total_slippage_cost_rmb: number;
  total_fees_rmb: number;
  price_improved_orders: number;
  by_symbol: Array<{
    key: string;
    order_count: number;
    filled_notional: number;
    vwap_slippage_bps: number;
    slippage_cost_rmb: number;
    fees_rmb: number;
    total_cost_bps: number;
  }>;
  by_source?: Array<{
    key: string;
    order_count: number;
    filled_notional: number;
    vwap_slippage_bps: number;
    slippage_cost_rmb: number;
    fees_rmb: number;
    total_cost_bps: number;
  }>;
}

export interface RecordingStatusResponse {
  active?: boolean;
  recording?: boolean;
  session_id?: string | null;
  symbols?: string[];
  symbol?: string | null;
  frame_count: number;
  max_frames?: number;
  source_mode?: string;
  mode?: string;
  note?: string;
}

export interface RecordingSessionSummary {
  session_id: string;
  symbols?: string[];
  symbol?: string;
  name?: string;
  source_mode?: string;
  mode?: string;
  frame_count: number;
  started_at?: string | number;
  note?: string;
}

// ==================== Backtest Lab v2 (Optimize / Walk-Forward / Monte Carlo / Portfolio) ====================
export interface BacktestOptimizeCandidate {
  rank: number;
  params: Record<string, number>;
  score: number;
  total_return_pct: number;
  alpha_pct: number;
  sharpe_ratio: number;
  sortino_ratio: number;
  calmar_ratio: number;
  max_drawdown_pct: number;
  win_rate_pct: number;
  total_trades: number;
}

export interface BacktestOptimizeResponse {
  symbol: string;
  name: string;
  strategy: string;
  period: string;
  metric: string;
  combinations_tested: number;
  best_params: Record<string, number>;
  best_score: number;
  candidates: BacktestOptimizeCandidate[];
}

export interface WalkForwardFoldResult {
  fold: number;
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  train_bars: number;
  test_bars: number;
  selected_params: Record<string, number>;
  is_return_pct: number;
  is_sharpe: number;
  is_max_drawdown_pct: number;
  oos_return_pct: number;
  oos_benchmark_pct: number;
  oos_sharpe: number;
  oos_max_drawdown_pct: number;
  oos_trades: number;
}

export interface WalkForwardResponse {
  symbol: string;
  name: string;
  strategy: string;
  strategy_name: string;
  period: string;
  metric: string;
  folds_completed: number;
  is_avg_return_pct: number;
  is_avg_sharpe: number;
  oos_compounded_return_pct: number;
  oos_avg_return_pct: number;
  oos_avg_sharpe: number;
  oos_worst_drawdown_pct: number;
  walk_forward_efficiency: number;
  overfit_risk_label: string;
  folds: WalkForwardFoldResult[];
}

export interface MonteCarloHistBin {
  bin_low_pct: number;
  bin_high_pct: number;
  bin_mid_pct: number;
  count: number;
  prob_pct: number;
}

export interface MonteCarloResponse {
  symbol: string;
  name: string;
  strategy: string;
  strategy_name: string;
  period: string;
  simulations: number;
  resampling_basis: string;
  sample_count: number;
  initial_cash: number;
  baseline_return_pct: number;
  baseline_max_drawdown_pct: number;
  p05_terminal_equity: number;
  p25_terminal_equity: number;
  p50_terminal_equity: number;
  p75_terminal_equity: number;
  p95_terminal_equity: number;
  p05_return_pct: number;
  p50_return_pct: number;
  p95_return_pct: number;
  p50_max_drawdown_pct: number;
  p95_max_drawdown_pct: number;
  prob_profit_pct: number;
  prob_ruin_pct: number;
  ruin_threshold_pct: number;
  fan_percentiles?: Record<string, number[]>;
  return_histogram?: MonteCarloHistBin[];
}

// ==================== Quant Research Lab (Alpha Rank / RRG / Pairs / ORB / Streak Ladder / Journal) ====================
export interface AlphaRankItem {
  rank: number;
  symbol: string;
  name: string;
  sector: string;
  last_price: number;
  change_pct: number;
  composite_z: number;
  percentile: number;
  rating: 'STRONG_BUY' | 'OVERWEIGHT' | 'NEUTRAL' | 'UNDERWEIGHT';
  pillar_zscores: Record<string, number>;
}

export interface AlphaRankResponse {
  timestamp: number;
  preset: string;
  weights_used?: Record<string, number>;
  universe_size: number;
  long_short_spread_z?: number;
  rankings: AlphaRankItem[];
  top_k_rebalance_weights: Record<string, number>;
}

export interface RrgTrailPoint {
  date: string;
  rs_ratio: number;
  rs_momentum: number;
}

export interface RrgSymbolItem {
  symbol: string;
  name: string;
  sector: string;
  quadrant: 'LEADING' | 'WEAKENING' | 'LAGGING' | 'IMPROVING';
  quadrant_cn: string;
  rs_ratio: number;
  rs_momentum: number;
  distance_from_center?: number;
  heading_deg?: number;
  relative_return_20d_pct: number;
  tail?: RrgTrailPoint[];
}

export interface RrgResponse {
  timestamp: number;
  benchmark: string;
  aligned_days: number;
  quadrant_counts: Record<string, number>;
  items: RrgSymbolItem[];
}

export interface PairsSpreadPoint {
  date: string;
  price_a: number;
  price_b: number;
  spread: number;
  zscore: number;
}

export interface PairsAnalyzeResponse {
  symbol_a: string;
  name_a: string;
  symbol_b: string;
  name_b: string;
  aligned_days: number;
  hedge_ratio_beta: number;
  intercept_alpha: number;
  r_squared: number;
  pearson_corr: number;
  half_life_days?: number | null;
  spread_mean?: number;
  spread_std?: number;
  current_spread?: number;
  current_zscore: number;
  z_crossing_count?: number;
  max_abs_zscore?: number;
  signal: 'LONG_A_SHORT_B' | 'SHORT_A_LONG_B' | 'CLOSE_CONVERGED' | 'NEUTRAL';
  cointegration_quality: 'STRONG' | 'MODERATE' | 'WEAK';
  summary: string;
  series?: PairsSpreadPoint[];
}

export interface OrbScannerItem {
  symbol: string;
  name: string;
  cap_tier: string;
  last_price: number;
  change_pct: number;
  orb15_high: number;
  orb15_low: number;
  orb30_high: number;
  orb30_low: number;
  orb_state: string;
  intraday_vwap: number;
  dist_to_vwap_pct: number;
  vwap_reclaim_signal: string;
  intraday_strength_score: number;
}

export interface OrbScannerResponse {
  timestamp: number;
  cst_time: string;
  source_mode: string;
  scanned_count: number;
  all_items: OrbScannerItem[];
  summary: string;
}

export interface StreakLadderResponse {
  timestamp: number;
  cst_time: string;
  trade_date: string;
  source?: string;
  sealed_limit_up_count: number;
  broken_board_count: number;
  limit_down_count: number;
  broken_board_rate_pct: number;
  seal_success_rate_pct: number;
  max_streak: number;
  space_dragon?: LimitPoolStock | null;
  relay_ecology_label: string;
  tiers: Array<{ streak: number; label: string; count: number; stocks: LimitPoolStock[] }>;
  dominant_themes: Array<{ theme: string; limit_up_count: number; broken_count: number; lead_name: string; max_streak: number }>;
  broken_samples?: LimitPoolStock[];
  summary: string;
}

export interface RoundTripTradeRecord {
  trade_no: number;
  symbol: string;
  name: string;
  quantity: number;
  entry_time: string;
  exit_time: string;
  holding_sec: number;
  entry_price: number;
  exit_price: number;
  gross_pnl_rmb: number;
  total_fees_rmb: number;
  net_pnl_rmb: number;
  net_return_pct: number;
  outcome: 'WIN' | 'LOSS' | 'FLAT';
  source: string;
}

export interface SymbolPnlSummary {
  symbol: string;
  name: string;
  closed_trades: number;
  win_rate_pct: number;
  net_pnl_rmb: number;
  total_fees_rmb: number;
  avg_return_pct: number;
}

export interface JournalEquityPoint {
  trade_no: number;
  exit_time: string;
  symbol: string;
  name: string;
  trade_pnl_rmb: number;
  cum_net_pnl_rmb: number;
  drawdown_rmb: number;
}

export interface TradingJournalResponse {
  timestamp: number;
  closed_trades: number;
  win_trades: number;
  loss_trades: number;
  win_rate_pct: number;
  total_gross_pnl_rmb: number;
  total_fees_rmb: number;
  total_net_pnl_rmb: number;
  avg_win_rmb?: number;
  avg_loss_rmb?: number;
  payoff_ratio: number;
  profit_factor: number;
  expectancy_rmb: number;
  max_consecutive_wins: number;
  max_consecutive_losses: number;
  avg_holding_sec?: number;
  max_realized_drawdown_rmb?: number;
  best_trade?: RoundTripTradeRecord | null;
  worst_trade?: RoundTripTradeRecord | null;
  by_symbol?: SymbolPnlSummary[];
  cumulative_pnl_curve?: JournalEquityPoint[];
  trades: RoundTripTradeRecord[];
}

export interface SmartOrderSizeResponse {
  symbol: string;
  name: string;
  board: string;
  cap_tier: string;
  side: Side;
  source_mode: string;
  ref_price: number;
  account_equity_rmb?: number;
  available_cash_rmb?: number;
  margin_buying_power_applied?: boolean;
  recommended_quantity: number;
  recommended_notional_rmb: number;
  expected_slippage_bps: number;
  est_avg_price: number;
  l5_depth_rmb: number;
  book_participation_pct: number;
  binding_constraint: string;
  recommended_algo: string;
  suggested_slices: number;
  stop_loss_price?: number;
  take_profit_price?: number;
  max_loss_rmb?: number;
  target_profit_rmb?: number;
  risk_reward_ratio?: number;
  warnings: string[];
  summary: string;
}

export interface ImpactCurvePoint {
  order_rmb: number;
  quantity_shares: number;
  buy_fill_pct: number;
  buy_avg_price: number;
  buy_slippage_bps: number;
  buy_levels_swept: number;
  buy_exhausts_book: boolean;
  sell_fill_pct: number;
  sell_avg_price: number;
  sell_slippage_bps: number;
  sell_levels_swept: number;
  sell_exhausts_book: boolean;
}

export interface ImpactCurveResponse {
  symbol: string;
  name: string;
  cap_tier: string;
  source_mode: string;
  last_price: number;
  spread_bps: number;
  bid5_rmb: number;
  ask5_rmb: number;
  adv_20d_rmb: number;
  kyle_lambda_buy_bps_per_1m: number;
  kyle_lambda_sell_bps_per_1m: number;
  capacity_50bps_buy_rmb: number;
  capacity_50bps_sell_rmb: number;
  breakout_ask5_rmb: number;
  breakout_bid5_rmb: number;
  points: ImpactCurvePoint[];
  summary: string;
}

export interface PortfolioOptimizeResponse {
  timestamp: number;
  objective: string;
  aligned_days: number;
  shrinkage_alpha: number;
  risk_free_rate_pct: number;
  expected_ann_return_pct: number;
  ann_vol_pct: number;
  sharpe_ratio: number;
  diversification_ratio: number;
  allocations: Array<{
    symbol: string;
    name: string;
    weight_pct: number;
    expected_ann_return_pct: number;
    ann_vol_pct: number;
    marginal_risk_pct: number;
    risk_contribution_pct: number;
  }>;
  efficient_frontier?: Array<{
    ann_vol_pct: number;
    expected_ann_return_pct: number;
    sharpe_ratio: number;
    weights_pct: Record<string, number>;
  }>;
  rebalance_target_weights: Record<string, number>;
}

export interface RebalanceLegPlan {
  symbol: string;
  name: string;
  current_weight_pct: number;
  target_weight_pct: number;
  drift_pct: number;
  action: 'BUY' | 'SELL' | 'HOLD';
  planned_quantity: number;
  executed_quantity: number;
  ref_price: number;
  avg_fill_price: number;
  est_notional_rmb: number;
  order_id?: string | null;
  status: 'PLANNED' | 'EXECUTED' | 'SKIPPED_DUST' | 'BLOCKED_T1' | 'REJECTED';
  message: string;
}

export interface RebalanceResponse {
  weighting_mode: string;
  dry_run: boolean;
  equity_before_rmb: number;
  cash_reserve_pct: number;
  target_weights_pct: Record<string, number>;
  total_sell_rmb: number;
  total_buy_rmb: number;
  executed_legs: number;
  legs: RebalanceLegPlan[];
}

export interface TacticalScannerItem {
  symbol: string;
  name: string;
  sector: string;
  cap_tier: string;
  last_price: number;
  change_pct: number;
  active_tactical_play: string;
  tactical_play_cn: string;
  cvd_divergence: string;
  cvd_divergence_cn: string;
  divergence_strength: number;
  inst_cvd_rmb: number;
  retail_cvd_rmb: number;
  spoof_wall_active: boolean;
  spoof_wall_side?: string | null;
  spoof_wall_lots: number;
  iceberg_active_side?: string | null;
  iceberg_hidden_lots: number;
  margin_crowding_score: number;
  margin_crowding_label: string;
  board_state: string;
  attention_score: number;
  visibility_label: string;
  signal_score: number;
  signal_tags: string[];
}

export interface MarketTacticalScannerResponse {
  timestamp: number;
  symbols_scanned: number;
  active_playbooks_count: number;
  bullish_absorption_count: number;
  bearish_distribution_count: number;
  spoof_or_iceberg_count: number;
  crowded_margin_count: number;
  items: TacticalScannerItem[];
  summary: string;
}

export interface ExecutionQualityBucket {
  bucket: string;
  orders_count: number;
  filled_notional_rmb: number;
  avg_slippage_bps: number;
  maker_ratio_pct: number;
  total_fee_rmb: number;
}

export interface ExecutionQualityResponse {
  timestamp: number;
  total_filled_orders: number;
  total_fills: number;
  total_notional_rmb: number;
  overall_score: number;
  weighted_slippage_bps: number;
  total_slippage_cost_rmb: number;
  price_improvement_rmb: number;
  total_fees_rmb: number;
  fee_drag_bps: number;
  maker_fill_ratio_pct: number;
  by_cap_tier: ExecutionQualityBucket[];
  by_order_type: ExecutionQualityBucket[];
  diagnostics: string[];
  summary: string;
}

export interface ExposureBucket {
  label: string;
  gross_rmb: number;
  net_rmb: number;
  weight_pct: number;
  unrealized_pnl_rmb: number;
  count: number;
}

export interface PositionLiquidityHealth {
  symbol: string;
  name: string;
  side: 'LONG' | 'SHORT';
  sector: string;
  cap_tier: string;
  board: string;
  market_value_rmb: number;
  weight_pct: number;
  t1_locked_pct: number;
  adv_20d_rmb: number;
  days_to_liquidate_10pct_adv: number;
  band_1pct_rmb: number;
  est_exit_impact_pct: number;
  overhead_chip_pressure: number;
  board_state: string;
  attention_score: number;
}

export interface PortfolioAttributionResponse {
  timestamp: number;
  account_id: string;
  total_equity_rmb: number;
  cash_weight_pct: number;
  long_exposure_rmb: number;
  short_exposure_rmb: number;
  gross_exposure_rmb: number;
  net_exposure_rmb: number;
  gross_exposure_pct: number;
  net_exposure_pct: number;
  t1_locked_weight_pct: number;
  weighted_days_to_liquidate: number;
  hhi_index?: number;
  effective_positions?: number;
  top1_weight_pct?: number;
  diversification_grade?: string;
  sector_exposures: ExposureBucket[];
  cap_tier_exposures: ExposureBucket[];
  board_exposures: ExposureBucket[];
  positions_health: PositionLiquidityHealth[];
  risk_warnings: string[];
  summary: string;
}

export interface ReturnFactsSnapshot {
  n_minutes: number;
  sigma_1m_bps: number;
  excess_kurtosis: number;
  acf1_ret: number;
  abs_acf_1_5: number;
  jump_freq_pct: number;
  max_abs_move_bps: number;
  zero_ret_pct: number;
  vol_absret_corr: number;
  vol_p95_med_ratio: number;
  zero_vol_min_pct: number;
  tick_bps: number;
  range_pct: number;
}

export interface StylizedFactsItem {
  symbol: string;
  name: string;
  cap_tier: string;
  last_price: number;
  live: ReturnFactsSnapshot;
  sim: ReturnFactsSnapshot;
  fidelity_score: number;
  fidelity_breakdown: Record<string, number>;
  target_sigma_1m_bps: number;
  target_source: string;
  vol_calib_mult: number;
  diagnosis: string;
}

export interface StylizedFactsResponse {
  timestamp: number;
  cst_time: string;
  market_session: string;
  refreshed_live: boolean;
  symbols_count: number;
  avg_fidelity_score: number;
  items: StylizedFactsItem[];
  summary: string;
}

export interface FactorLoadingItem {
  symbol: string;
  name: string;
  sector: string;
  pc1_loading: number;
  pc2_loading: number;
  pc3_loading: number;
  sector_loading: number;
  systematic_r2: number;
}

export interface CorrelationPairItem {
  symbol_a: string;
  name_a: string;
  symbol_b: string;
  name_b: string;
  same_sector: boolean;
  live_corr: number;
  sim_corr: number;
  abs_diff: number;
}

export interface CorrelationFidelityResponse {
  timestamp: number;
  cst_time: string;
  market_session: string;
  factor_source: 'PRIOR' | 'LIVE_PCA';
  aligned_live_minutes: number;
  aligned_sim_minutes: number;
  symbols_count: number;
  explained_var_ratios: number[];
  live_avg_same_sector_corr: number;
  sim_avg_same_sector_corr: number;
  live_avg_cross_sector_corr: number;
  sim_avg_cross_sector_corr: number;
  matrix_mae: number;
  fidelity_score: number;
  top_positive_pairs: CorrelationPairItem[];
  top_seesaw_pairs: CorrelationPairItem[];
  factor_loadings: FactorLoadingItem[];
  summary: string;
}

export interface IntradayRegimeBucketComparison {
  bucket: string;
  live_volume_mult: number;
  sim_volume_mult: number;
  live_volatility_mult: number;
  sim_volatility_mult: number;
  live_bars: number;
  sim_bars: number;
}

export interface IntradayRegimeProfileResponse {
  timestamp: number;
  cst_time: string;
  market_session: string;
  symbols_count: number;
  current_sim_regime: string;
  live_mean_lunch_gap_bps: number;
  sim_mean_lunch_gap_bps: number;
  volume_curve_mae: number;
  volatility_curve_mae: number;
  regime_fidelity_score: number;
  buckets: IntradayRegimeBucketComparison[];
  summary: string;
}

export interface FootprintLevel {
  price: number;
  buy_lots: number;
  sell_lots: number;
  neutral_lots: number;
  total_lots: number;
  delta_lots: number;
  delta_pct: number;
  big_order_lots: number;
  imbalance_flag: 'BUY_IMBALANCE' | 'SELL_IMBALANCE' | 'BALANCED';
}

export interface OrderflowFootprintResponse {
  symbol: string;
  name: string;
  timestamp: number;
  last_price: number;
  ticks_analyzed: number;
  total_buy_lots: number;
  total_sell_lots: number;
  cumulative_delta_lots: number;
  delta_ratio_pct: number;
  poc_price: number;
  vah_price: number;
  val_price: number;
  value_area_vol_pct: number;
  price_location: 'ABOVE_VAH' | 'INSIDE_VA' | 'BELOW_VAL';
  buy_imbalance_levels: number;
  sell_imbalance_levels: number;
  cvd_divergence: 'BULLISH_ABSORPTION' | 'BEARISH_EXHAUSTION' | 'ALIGNED';
  orderflow_summary: string;
  levels: FootprintLevel[];
}

export interface TimeframeSignalItem {
  period: string;
  bars_used: number;
  last_close: number;
  ma5: number;
  ma20: number;
  rsi_14: number;
  macd_hist: number;
  momentum_5bar_pct: number;
  trend_bias: 'STRONG_BULL' | 'BULL' | 'NEUTRAL' | 'BEAR' | 'STRONG_BEAR';
  score: number;
}

export interface MtfConfluenceResponse {
  symbol: string;
  name: string;
  timestamp: number;
  last_price: number;
  confluence_score: number;
  aligned_bull_count: number;
  aligned_bear_count: number;
  overall_verdict: string;
  timeframes: TimeframeSignalItem[];
}

export interface ChartPatternHit {
  pattern_code: string;
  pattern_cn: string;
  date: string;
  direction: 'BULLISH' | 'BEARISH' | 'NEUTRAL';
  confidence: number;
  price_level: number;
  rationale: string;
}

export interface ChartPatternsResponse {
  symbol: string;
  name: string;
  timestamp: number;
  bars_scanned: number;
  bullish_count: number;
  bearish_count: number;
  net_bias: 'BULLISH' | 'BEARISH' | 'NEUTRAL';
  patterns: ChartPatternHit[];
  summary: string;
}

export interface KeyPriceLevel {
  price: number;
  distance_pct: number;
  kind: 'RESISTANCE' | 'SUPPORT' | 'PIVOT';
  source: string;
  label: string;
  strength: number;
}

export interface KeyLevelsResponse {
  symbol: string;
  name: string;
  timestamp: number;
  last_price: number;
  vwap: number;
  vwap_upper_1s: number;
  vwap_lower_1s: number;
  vwap_upper_2s: number;
  vwap_lower_2s: number;
  vwap_zscore: number;
  nearest_resistance?: KeyPriceLevel | null;
  nearest_support?: KeyPriceLevel | null;
  reward_risk_ratio?: number | null;
  resistances: KeyPriceLevel[];
  supports: KeyPriceLevel[];
  summary: string;
}

export interface PortfolioSleeveSummary {
  symbol: string;
  name: string;
  weight_pct: number;
  allocated_cash: number;
  final_equity: number;
  total_return_pct: number;
  benchmark_return_pct: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  total_trades: number;
  total_fees_paid: number;
}

export interface PortfolioBacktestResponse {
  strategy: string;
  strategy_name: string;
  period: string;
  aligned_bars: number;
  start_date: string;
  end_date: string;
  initial_cash: number;
  final_equity: number;
  total_return_pct: number;
  benchmark_return_pct: number;
  alpha_pct: number;
  annualized_return_pct: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  sortino_ratio: number;
  calmar_ratio: number;
  total_fees_paid: number;
  total_impact_cost_rmb?: number;
  sleeves: PortfolioSleeveSummary[];
  correlation_matrix: Record<string, Record<string, number>>;
  curve: BacktestPoint[];
}

export type AlertMetric =
  | 'PRICE_GTE'
  | 'PRICE_LTE'
  | 'CHANGE_PCT_GTE'
  | 'CHANGE_PCT_LTE'
  | 'OBI_L5_GTE'
  | 'OBI_L5_LTE'
  | 'VPIN_GTE'
  | 'LIMIT_UP_SEAL'
  | 'LIMIT_DOWN_SEAL';

export interface AlertRuleRecord {
  alert_id: string;
  symbol: string;
  name: string;
  metric: AlertMetric;
  threshold: number;
  one_shot: boolean;
  cooldown_sec: number;
  status: 'ACTIVE' | 'TRIGGERED' | 'DISABLED';
  trigger_count: number;
  last_triggered_at?: number | null;
  last_value?: number | null;
  created_at: number;
  note: string;
}

export interface BasketLegResult {
  symbol: string;
  side: Side;
  resolved_quantity: number;
  status: 'PREVIEW_OK' | 'PREVIEW_REJECTED' | 'SUBMITTED' | 'REJECTED' | 'SKIPPED';
  order_id?: string | null;
  filled_qty: number;
  avg_fill_price: number;
  est_or_actual_amount: number;
  est_or_actual_slippage_bps: number;
  message: string;
}

export interface BasketOrderResponse {
  basket_id: string;
  dry_run: boolean;
  total_legs: number;
  accepted_legs: number;
  rejected_legs: number;
  total_notional_rmb: number;
  weighted_slippage_bps: number;
  results: BasketLegResult[];
}

export interface SectorFlowItem {
  category: string;
  name: string;
  board_type: 'INDUSTRY' | 'CONCEPT';
  avg_price: number;
  change_pct: number;
  turnover_pct: number;
  inflow_rmb: number;
  outflow_rmb: number;
  net_flow_rmb: number;
  net_ratio_pct: number;
  lead_symbol: string;
  lead_name: string;
  lead_price: number;
  lead_change_pct: number;
}

export interface SectorFlowsResponse {
  updated_at: number;
  board_type: 'INDUSTRY' | 'CONCEPT';
  source: string;
  top_inflows: SectorFlowItem[];
  top_outflows: SectorFlowItem[];
  total_net_flow_rmb: number;
}

export interface HotRankItem {
  rank: number;
  symbol: string;
  code: string;
  name: string;
  hot_score: number;
  change_pct: number;
  popularity_tag: string;
  concept_tags: string[];
}

export interface HotRankResponse {
  timestamp: number;
  source: string;
  items: HotRankItem[];
}

export interface SectorLeaderInfo {
  symbol: string;
  name: string;
  sector: string;
  concept_tags: string[];
  change_pct: number;
  attention_score: number;
  board_state: string;
  is_limit_up: boolean;
  direction: 'BULL_LEADER' | 'BEAR_DRAG';
}

export interface SectorPeerContagionItem {
  symbol: string;
  name: string;
  sector: string;
  cap_tier: string;
  leader_symbol: string;
  leader_name: string;
  shared_link: string;
  attention_boost: number;
  drift_boost_bps: number;
  retail_entry_rate_mult: number;
  visibility_label: string;
}

export interface SectorContagionResponse {
  timestamp: number;
  active_leaders: SectorLeaderInfo[];
  peer_resonances: SectorPeerContagionItem[];
  summary: string;
}

export interface HydratedHotStockItem {
  symbol: string;
  name: string;
  ths_hot_rank?: number | null;
  change_pct: number;
  cap_tier: string;
  float_cap_yi: number;
  adv_20d_rmb: number;
  real_trades_per_min: number;
  tick_lots_median: number;
  retail_trade_share_pct: number;
  band_1pct_rmb: number;
  concept_tags: string[];
  popularity_tag: string;
}

export interface HydrateHotStocksResponse {
  timestamp: number;
  scanned_hot_count: number;
  hydrated_count: number;
  items: HydratedHotStockItem[];
  summary: string;
}

export interface ExecutionScheduleOption {
  strategy: 'INSTANT_SWEEP' | 'TWAP' | 'VWAP_ASHARE_U' | 'POV_15' | 'ALMGREN_CHRISS_OPT';
  label: string;
  slices: number;
  est_duration_min: number;
  participation_rate_pct: number;
  spread_cost_bps: number;
  temporary_impact_bps: number;
  permanent_impact_bps: number;
  expected_is_bps: number;
  timing_risk_std_bps: number;
  risk_adjusted_score_bps: number;
  est_total_cost_rmb: number;
  slice_weights: number[];
}

export interface ExecutionSimResponse {
  symbol: string;
  name: string;
  side: Side;
  quantity: number;
  ref_price: number;
  order_notional_rmb: number;
  adv_rmb: number;
  order_pct_of_adv: number;
  daily_vol_pct: number;
  band_1pct_rmb: number;
  urgency: string;
  recommended_strategy: string;
  recommendation_reason: string;
  options: ExecutionScheduleOption[];
}

export interface SymbolFeeBreakdown {
  symbol: string;
  name: string;
  fills_count: number;
  turnover_rmb: number;
  commission_rmb: number;
  stamp_duty_rmb: number;
  transfer_fee_rmb: number;
  total_fee_rmb: number;
}

export interface ComplianceReportResponse {
  timestamp: number;
  account_id: string;
  trading_day: number;
  initial_cash_rmb: number;
  total_equity_rmb: number;
  net_pnl_rmb: number;
  buy_notional_rmb: number;
  sell_notional_rmb: number;
  total_turnover_rmb: number;
  total_commission_rmb: number;
  total_stamp_duty_rmb: number;
  total_transfer_fee_rmb: number;
  total_trade_fees_rmb: number;
  dividend_net_received_rmb: number;
  dividend_tax_paid_rmb: number;
  margin_interest_paid_rmb: number;
  margin_interest_accrued_rmb: number;
  effective_fee_bps: number;
  fee_drag_on_initial_pct: number;
  orders_total: number;
  orders_filled: number;
  orders_cancelled: number;
  orders_rejected: number;
  fills_total: number;
  cancel_to_order_ratio_pct: number;
  order_to_trade_ratio: number;
  stp_prevented_count: number;
  risk_reject_count: number;
  margin_liquidation_count: number;
  alert_triggered_count: number;
  compliance_status: 'COMPLIANT' | 'ATTENTION_HIGH_CANCEL_RATIO' | 'WARNING_RISK_OR_MARGIN';
  compliance_notes: string[];
  by_symbol_fees?: SymbolFeeBreakdown[];
}

export interface MarginLiquidationResponse {
  triggered: boolean;
  dry_run: boolean;
  maintenance_ratio_before_pct?: number | null;
  maintenance_ratio_after_pct?: number | null;
  debt_before_rmb: number;
  debt_after_rmb: number;
  repaid_rmb: number;
  liquidated_orders: Array<Record<string, any>>;
  message: string;
}

export interface AuditEventRecord {
  event_id: string;
  timestamp: number;
  time_str: string;
  event_type: string;
  severity: 'INFO' | 'WARN' | 'CRITICAL';
  symbol: string;
  source: string;
  summary: string;
  payload: Record<string, any>;
}

export interface AbnormalMonitorResponse {
  symbol: string;
  name: string;
  board: string;
  benchmark_symbol: string;
  benchmark_name: string;
  last_price: number;
  status: 'NORMAL' | 'APPROACHING_ABNORMAL' | 'ABNORMAL_TRIGGERED' | 'SEVERE_ABNORMAL_WARNING';
  rule_3d_threshold_pct: number;
  rule_10d_threshold_pct: number;
  rule_30d_threshold_pct: number;
  stock_return_3d_pct: number;
  benchmark_return_3d_pct: number;
  deviation_3d_pct: number;
  headroom_3d_pct: number;
  stock_return_10d_pct: number;
  benchmark_return_10d_pct: number;
  deviation_10d_pct: number;
  headroom_10d_pct: number;
  stock_return_30d_pct: number;
  benchmark_return_30d_pct: number;
  deviation_30d_pct: number;
  headroom_30d_pct: number;
  next_day_abnormal_trigger_price: number;
  next_day_severe_trigger_price: number;
  warning_summary: string;
}

export interface MarketAttentionResponse {
  symbol: string;
  name: string;
  timestamp: number;
  cap_tier: string;
  last_price: number;
  change_pct: number;
  rapid_3m_change_pct: number;
  attention_score: number;
  visibility_stage: 'UNNOTICED' | 'RADAR_ALERT' | 'GAINERS_LIST' | 'HOT_RANK_FRENZY' | 'LIMIT_BOARD_FOCUS';
  visibility_label: string;
  discovery_elasticity: number;
  retail_entry_rate_mult: number;
  retail_fomo_sentiment: number;
  retail_agent_share_pct: number;
  base_trades_per_min: number;
  effective_trades_per_min: number;
  retail_bid_expansion_mult: number;
  ths_hot_rank?: number | null;
  volume_profile_source: string;
  summary: string;
}

export interface StockVolumeProfileResponse {
  symbol: string;
  code: string;
  name: string;
  source: string;
  updated_at: number;
  cap_tier: 'MICRO' | 'SMALL' | 'MID' | 'MEGA';
  float_cap_yi: number;
  adv_5d_rmb: number;
  adv_20d_rmb: number;
  adv_20d_lots: number;
  avg_turnover_rate_20d_pct: number;
  realized_vol_20d_pct: number;
  real_daily_prints: number;
  real_trades_per_min: number;
  tick_lots_p25: number;
  tick_lots_median: number;
  tick_lots_p75: number;
  tick_lots_p90: number;
  avg_trade_rmb: number;
  retail_trade_share_pct: number;
  big_trade_share_pct: number;
  ths_hot_rank?: number | null;
  ths_hot_score: number;
  popularity_tag: string;
}

export interface SimCapitalFlowPoint {
  time_str: string;
  price: number;
  main_net_rmb: number;
  retail_net_rmb: number;
  super_large_net_rmb: number;
  large_net_rmb: number;
}

export interface SimCapitalFlowResponse {
  symbol: string;
  name: string;
  timestamp: number;
  last_price: number;
  change_pct: number;
  total_turnover_rmb: number;
  super_large_buy_rmb: number;
  super_large_sell_rmb: number;
  super_large_net_rmb: number;
  large_buy_rmb: number;
  large_sell_rmb: number;
  large_net_rmb: number;
  medium_buy_rmb: number;
  medium_sell_rmb: number;
  medium_net_rmb: number;
  small_buy_rmb: number;
  small_sell_rmb: number;
  small_net_rmb: number;
  main_net_rmb: number;
  main_net_pct: number;
  retail_net_rmb: number;
  retail_net_pct: number;
  flow_pattern: string;
  curve: SimCapitalFlowPoint[];
  summary: string;
}

export interface LiveMarketWindResponse {
  timestamp: number;
  cst_time: string;
  market_phase: string;
  mirror_live_wind: boolean;
  live_shadow_enabled: boolean;
  shadow_strength: number;
  index_composite_chg_pct: number;
  live_limit_up_count: number;
  live_limit_down_count: number;
  live_max_streak: number;
  market_wind_regime: 'STRONG_BULL' | 'MILD_BULL' | 'ROTATION' | 'MILD_BEAR' | 'PANIC_SELL';
  market_drift_bias_bps: number;
  hot_concepts: string[];
  summary: string;
}

export interface ScreenerHit {
  symbol: string;
  code: string;
  name: string;
  sector: string;
  board: string;
  cap_tier: string;
  last_price: number;
  change_pct: number;
  turnover_rate: number;
  turnover_amount: number;
  volume_ratio: number;
  pe_ttm: number;
  pb: number;
  market_cap_yi: number;
  float_cap_yi: number;
  obi_l5: number;
  spread_bps: number;
  vpin_score: number;
  band_1pct_rmb: number;
  ask_top5_rmb: number;
  bid_top5_rmb: number;
  is_limit_up: boolean;
  is_limit_down: boolean;
}

export interface ScreenerResponse {
  universe_size: number;
  matched_count: number;
  hits: ScreenerHit[];
}

export interface WebhookRecord {
  webhook_id: string;
  url: string;
  events: string[];
  enabled: boolean;
  has_secret: boolean;
  created_at: number;
  note: string;
  deliveries_ok: number;
  deliveries_failed: number;
}

export interface WebhookDeliveryRecord {
  delivery_id: string;
  webhook_id: string;
  event_id: string;
  event_type: string;
  url: string;
  status_code: number;
  success: boolean;
  latency_ms: number;
  timestamp: number;
  error: string;
}

export interface SystemMetricsResponse {
  uptime_sec: number;
  mode: string;
  active_symbol: string;
  watchlist_count: number;
  ws_subscribers: number;
  default_stp_mode: string;
  sim_ticks_processed: number;
  orders_total: number;
  orders_filled: number;
  orders_rejected: number;
  fills_total: number;
  stp_events_count: number;
  active_algo_tasks: intOrNum;
  arena_enabled: boolean;
  webhooks_registered: number;
  webhook_deliveries_ok: number;
  webhook_deliveries_failed: number;
  audit_events_buffered: number;
  cache_entries: Record<string, number>;
}
type intOrNum = number;

export interface StockMicrostructureResponse {
  symbol: string;
  name: string;
  mode: string;
  timestamp: number;
  last_price: number;
  mid_price: number;
  microprice: number;
  microprice_skew_bps: number;
  spread_bps: number;
  obi_l1: number;
  obi_l5: number;
  obi_l10: number;
  bid_hhi: number;
  ask_hhi: number;
  ask5_rmb: number;
  ask10_rmb: number;
  bid5_rmb: number;
  bid10_rmb: number;
  cap_tier: string;
  band_1pct_rmb: number;
  vpin_toxicity: number;
  aggressive_buy_ratio_pct: number;
  realized_tick_vol_bps: number;
  market_regime: string;
  cvd_divergence: string;
  cvd_net_rmb: number;
}

export interface QuantFactorsResponse {
  symbol: string;
  name: string;
  timestamp: number;
  last_price: number;
  ret_1d_pct: number;
  ret_5d_pct: number;
  ret_20d_pct: number;
  ret_60d_pct: number;
  ma5: number;
  ma10: number;
  ma20: number;
  ma60: number;
  ma_alignment: 'BULLISH' | 'BEARISH' | 'MIXED';
  dist_ma20_pct: number;
  rsi_14: number;
  kdj_k: number;
  kdj_d: number;
  kdj_j: number;
  boll_zscore: number;
  atr_14: number;
  atr_pct: number;
  realized_vol_20d_ann_pct: number;
  amihud_illiquidity: number;
  vol_ratio_5d: number;
  vwap_deviation_pct: number;
  obi_l5: number;
  microprice_skew_bps: number;
  vpin_toxicity: number;
  band_1pct_rmb: number;
  composite_alpha_score: number;
  signal_regime: string;
}

export interface StockCalendarEvent {
  event_date: string;
  event_type: string;
  title: string;
  detail: string;
  status: string;
}

export interface StockCalendarResponse {
  symbol: string;
  code: string;
  name: string;
  source: string;
  updated_at: number;
  events: StockCalendarEvent[];
}

export interface StockRegimeResponse {
  symbol: string;
  name: string;
  timestamp: number;
  bars_used: number;
  hurst_exponent: number;
  adx_14: number;
  plus_di_14: number;
  minus_di_14: number;
  efficiency_ratio_20: number;
  realized_vol_5d_ann_pct: number;
  realized_vol_20d_ann_pct: number;
  vol_ratio_5_20: number;
  vol_regime: string;
  regime: string;
  regime_cn: string;
  recommended_strategy: string;
  summary: string;
}

export interface CorrelationSymbolStat {
  symbol: string;
  name: string;
  sector: string;
  ann_return_pct: number;
  ann_vol_pct: number;
  beta_csi300: number;
  sharpe_ratio: number;
  avg_peer_corr: number;
}

export interface CorrelationMatrixResponse {
  timestamp: number;
  aligned_days: number;
  symbols: string[];
  correlation_matrix: Record<string, Record<string, number>>;
  symbol_stats: CorrelationSymbolStat[];
  most_correlated_pair: Record<string, any>;
  least_correlated_pair: Record<string, any>;
}

export interface LiveOrderbookRadarItem {
  symbol: string;
  name: string;
  cap_tier: string;
  last_price: number;
  change_pct: number;
  volume_ratio: number;
  bid5_rmb: number;
  ask5_rmb: number;
  obi_l5: number;
  microprice_skew_bps: number;
  whale_bid_wall_price?: number | null;
  whale_bid_wall_rmb: number;
  whale_ask_wall_price?: number | null;
  whale_ask_wall_rmb: number;
  is_limit_up: boolean;
  is_limit_down: boolean;
  seal_amount_rmb: number;
  anomaly_score: number;
  signal_tag: string;
  detail: string;
}

export interface LiveOrderbookRadarResponse {
  timestamp: number;
  cst_time: string;
  source_mode: string;
  scanned_count: number;
  top_bull_imbalance: LiveOrderbookRadarItem[];
  top_bear_imbalance: LiveOrderbookRadarItem[];
  all_items: LiveOrderbookRadarItem[];
  summary: string;
}

export interface SimCalibrationItem {
  symbol: string;
  name: string;
  cap_tier: string;
  live_price: number;
  sim_price: number;
  live_change_pct: number;
  live_volume_ratio: number;
  live_turnover_wan: number;
  adv_20d_wan: number;
  live_l5_rmb: number;
  sim_l5_rmb: number;
  l5_ratio_sim_to_live: number | null;
  live_spread_bps: number;
  sim_spread_bps: number;
  live_trades_per_min: number;
  sim_effective_tpm: number;
  live_retail_share_pct: number;
  ths_hot_rank?: number | null;
  book_valid_continuous: boolean;
  calibration_status?: string;
}

export interface SimCalibrationReportResponse {
  timestamp: number;
  cst_time: string;
  market_phase: string;
  calibrated_count: number;
  continuous_book_samples: number;
  hot_stocks_synced: number;
  avg_depth_fidelity_pct: number;
  avg_tpm_fidelity_pct: number;
  auto_sync_enabled: boolean;
  items: SimCalibrationItem[];
}

export interface SimBreadthBucket {
  label: string;
  count: number;
  tone: 'up' | 'flat' | 'down';
}

export interface AdlPoint {
  day: number;
  label: string;
  adl: number;
  up_count: number;
  down_count: number;
  limit_up_count: number;
}

export interface SimMarketBreadthResponse {
  timestamp: number;
  trading_day: number;
  total_count: number;
  up_count: number;
  down_count: number;
  flat_count: number;
  up_ratio_pct: number;
  median_change_pct: number;
  limit_up_count: number;
  limit_down_count: number;
  broken_board_count: number;
  broken_board_rate_pct: number;
  total_turnover_yi: number;
  sentiment_score: number;
  sentiment_label: string;
  active_mainline_sector: string;
  mainline_phase_cn: string;
  mainline_leader_name: string;
  defensive_counter_sector: string;
  buckets: SimBreadthBucket[];
  adl_current: number;
  adl_history: AdlPoint[];
  summary: string;
}

export interface FidelityHistoryPoint {
  timestamp: number;
  cst_time: string;
  market_phase: string;
  calibrated_count: number;
  continuous_book_samples: number;
  avg_depth_fidelity_pct: number;
  avg_tpm_fidelity_pct: number;
  market_wind_regime: string;
  live_limit_up_count: number;
  live_broken_rate_pct: number;
}

export interface FidelityHistoryResponse {
  timestamp: number;
  samples_count: number;
  latest_depth_fidelity_pct: number;
  avg_session_depth_fidelity_pct: number;
  latest_tpm_fidelity_pct: number;
  live_broken_rate_pct: number;
  points: FidelityHistoryPoint[];
  summary: string;
}

export interface SecurityStatusResponse {
  auth_enabled: boolean;
  configured_keys_count: number;
  rate_limit_enabled: boolean;
  rate_limit_rps: number;
  rate_limit_burst: number;
  blocked_auth_count: number;
  blocked_rate_count: number;
}

export interface RadarAlertItem {
  id: string;
  time_str: string;
  symbol: string;
  name: string;
  sector: string;
  price: number;
  change_pct: number;
  category: 'BOARD' | 'MOMENTUM' | 'FLOW' | 'COMPLIANCE';
  tag: string;
  severity: 'UP' | 'DOWN' | 'WARN' | 'INFO';
  message: string;
  rapid_3m_pct: number;
  volume_ratio: number;
  seal_amount_yuan: number;
  priority: number;
}

export interface RadarAlertsResponse {
  timestamp: number;
  mode: string;
  symbols_scanned: number;
  total_alerts: number;
  board_count: number;
  momentum_count: number;
  flow_count: number;
  items: RadarAlertItem[];
}

export interface TrainerBarMarker {
  bar_index: number;
  time: string;
  side: 'BUY' | 'SELL';
  price: number;
  lots: number;
  realized_pnl: number;
}

export interface TrainerSummaryReport {
  true_symbol: string;
  true_name: string;
  date_range: string;
  grade: 'S' | 'A' | 'B' | 'C' | 'D';
  strategy_return_pct: number;
  benchmark_return_pct: number;
  alpha_pct: number;
  max_drawdown_pct: number;
  trades_count: number;
  win_rate_pct: number;
  total_fees_rmb: number;
  comment: string;
  equity_curve_pct?: number[];
  benchmark_curve_pct?: number[];
  curve_dates?: string[];
}

export type TrainerPatternFocus =
  | 'ANY'
  | 'GOLDEN_PIT'
  | 'BREAKOUT_RETEST'
  | 'TREND_MARKUP'
  | 'HIGH_DISTRIBUTION';

export interface TrainerSessionResponse {
  session_id: string;
  mode: 'HISTORY_BLIND' | 'MAINFORCE_SIM';
  pattern_focus?: TrainerPatternFocus;
  pattern_label?: string;
  display_name: string;
  board?: string;
  board_label: string;
  day_current: number;
  day_total: number;
  finished: boolean;
  last_price: number;
  cash: number;
  position_qty: number;
  available_sell_qty: number;
  avg_cost: number;
  market_value: number;
  total_equity: number;
  return_pct: number;
  benchmark_return_pct: number;
  alpha_pct: number;
  realized_pnl: number;
  bars: KlineBar[];
  markers: TrainerBarMarker[];
  last_message: string;
  report?: TrainerSummaryReport | null;
}

export interface TrainerHistoryItem {
  session_id: string;
  finished_at: number;
  mode: 'HISTORY_BLIND' | 'MAINFORCE_SIM';
  pattern_focus: TrainerPatternFocus;
  pattern_label: string;
  true_symbol: string;
  true_name: string;
  date_range: string;
  grade: 'S' | 'A' | 'B' | 'C' | 'D';
  strategy_return_pct: number;
  benchmark_return_pct: number;
  alpha_pct: number;
  max_drawdown_pct: number;
  trades_count: number;
  win_rate_pct: number;
}

export interface TrainerHistoryResponse {
  total_rounds: number;
  avg_return_pct: number;
  avg_alpha_pct: number;
  beat_benchmark_rate_pct: number;
  best_alpha_pct: number;
  grade_counts: Record<string, number>;
  items: TrainerHistoryItem[];
}
