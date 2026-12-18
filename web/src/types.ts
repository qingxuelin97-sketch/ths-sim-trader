// API contract of simcore v3 (prices in native currency; account equity in CNY)

export interface Level { price: number; vol: number; n: number }
export interface AuctionInfo { price: number | null; vol: number; imbalance: number }

export interface SurveillanceTier {
  level: number
  cn: string
  until_day: number
  reason: string
  margin_banned: boolean
  daily_buy_cap: number | null
  threshold_mult: number
  suspend_until: number
}

export interface DeviationRadar {
  board: string
  tier: SurveillanceTier
  c3: number
  thr3: number | null
  headroom_3d: number | null
  c10: number
  headroom_10d: number | null
  streak: number
}

export interface Quote {
  symbol: string; code: string; name: string; board: string; board_cn: string; exchange: string; sector: string
  currency: string; fx_rate: number; t0: boolean; total_cap?: number | null
  price: number; prev_close: number; open: number | null; high: number | null; low: number | null
  change: number; pct: number; up_limit: number; dn_limit: number
  volume: number; amount: number; avg_price: number; turnover: number; vol_ratio: number; amplitude: number
  outer: number; inner: number; last_qty: number; weibi: number; weicha: number
  bids: Level[]; asks: Level[]; float_cap: number; float_shares: number
  phase: string; phase_cn: string; time: string; suspended: boolean; sealed_up: boolean; sealed_dn: boolean
  auction: AuctionInfo | null
  opened_board: number; lot: number; order_types: string[]
  bid_queue?: { vol: number; mine: boolean }[]; ask_queue?: { vol: number; mine: boolean }[]
  surveillance?: SurveillanceTier
  radar?: DeviationRadar
}

export interface ListRow {
  symbol: string; code: string; name: string; price: number; change: number; pct: number
  volume: number; amount: number; turnover: number; vol_ratio: number
  high: number | null; low: number | null; open: number | null; prev_close: number
  board: string; board_cn: string; exchange: string; currency: string; fx_rate: number; t0: boolean
  sector: string; amplitude: number; suspended: boolean; sealed_up: boolean; sealed_dn: boolean
  surv_level?: number
  bid1: number | null; ask1: number | null; speed5: number
}

/** 报价表一行（/api/market/table）：在 ListRow 基础上带行业、市值、拼音等 */
export interface MarketRow extends ListRow {
  industry: string; float_cap: number; total_cap: number; l1: boolean; py: string
  last_qty?: number          // 现手（后端若提供）
}
export interface MarketTable { total: number; offset: number; rows: MarketRow[]; board: string; sort: string; desc: boolean }
export interface SearchHit { symbol: string; code: string; name: string; py: string; board_cn: string }
export interface Breadth { up: number; down: number; flat: number; limit_up: number; limit_down: number; amount: number; total: number }

export interface Tick { time: string; price: number; vol: number; dir: 'B' | 'S' | ''; amt: number }

export interface MinutePoint { i: number; price: number; avg: number; vol: number; amt: number }
export interface Minute { symbol: string; prev_close: number; up_limit: number; dn_limit: number; points: MinutePoint[] }
export interface MinuteDay { date: string; prev_close: number; points: MinutePoint[] }
export interface Minute5 { symbol: string; days: MinuteDay[] }

export interface Bar {
  date: string; open: number; high: number; low: number; close: number
  volume: number; amount: number; sim?: boolean; live?: boolean
}

export interface IndexRow { symbol: string; name: string; last: number; prev_close: number; change: number; pct: number; market?: 'CN' | 'US' }
export interface Status {
  date: string; day_index: number; time: string; t: number; phase: string; phase_cn: string
  session_regime?: string; session_regime_cn?: string; watch_rate?: number
  speed: number; paused: boolean; auto_next_day: boolean; usd_cny?: number; indices: IndexRow[]
  fast_forward?: { target: string; then: string | null; paused_stocks: number } | null
  career?: { title: string; status: string; unread: number; open_events: number } | null
}

export interface Position {
  symbol: string; name: string; board?: string; currency?: string; fx_rate?: number; t0?: boolean
  total: number; sellable: number; locked: number; frozen: number
  cost: number; price: number; value: number; pnl: number; pnl_pct: number; today_pnl: number
}
export interface Account {
  role: string; sequence: number; today_pnl: number
  cash: number; available: number; frozen: number; market_value: number; equity: number; initial: number
  total_pnl: number; fees: number; positions: Position[]; reg_level: number
}
export interface OrderRec {
  oid: number; symbol: string; name: string; side: string; otype: string; otype_cn: string; price: number | null
  qty: number; filled: number; amount: number; avg_price: number; status: string; time: string; date: string
  msg: string; queue_ahead: number | null
}
export interface FillRec {
  time: string; date: string; oid: number; symbol: string; name: string; side: string
  price: number; qty: number; amount: number; fee: number
}

export interface RegCase {
  id: number; date: string; time: string; name: string; kind: string; detail: string; level: number; measure: string
  symbol?: string; day?: number; basis?: string
}
export interface Announcement { kind: string; detail: string; date: string; symbol: string; name: string; suspend: boolean }
export interface Alert { time: string; symbol: string; name: string; kind: string; value: string }
export interface Regulation {
  user: { level: number; measure: string | null; cases: RegCase[]; restricted: { symbol: string; name: string; until_day: number }[] }
  announcements: Announcement[]
  alerts: Alert[]
  rules: { name: string; rule: string }[]
}

export interface FlowBucket { key: 'super' | 'large' | 'medium' | 'small'; name: string; buy: number; sell: number; net: number }
export interface Flow { symbol: string; buckets: FlowBucket[]; main_net: number; history: { date: string; main_net: number }[] }

export interface Chips {
  symbol: string; date: string; price: number; profit_ratio: number; avg_cost: number
  cost_90: [number, number]; conc_90: number; cost_70: [number, number]; conc_70: number
  bins: { price: number; pct: number }[]
}

export interface Profile {
  symbol: string; code: string; name: string; sector: string; board_cn: string; exchange: string
  float_shares: number; total_shares: number | null; listing_date: string | null; ipo_price: number | null
  bps: number | null; eps: number | null; controller: string | null
  holders_count: number | null; holders_count_date: string | null
  top_float_holders: { name: string; shares: number; pct: number }[]
  source: string | null; plans: { kind: string; detail: string; date: string }[]
}

export interface NewsItem { symbol: string; name: string; time: string; title: string; impact: '利好' | '利空' | '公告' | string; date: string }

export interface FillEvent extends FillRec { type: 'fill' }
export interface RegEvent extends RegCase { type: 'regulation' }
export type UserEvent = FillEvent | RegEvent | { type: string; [k: string]: unknown }

export interface Frame {
  type: 'frame'; status: Status; quote: Quote; ticks: Tick[]; minute_tail: MinutePoint[]
  account: Account; list?: ListRow[]; events: UserEvent[]
  breadth?: Breadth
}

// ------------------------------------------------------------------ Workbench v3 types

export interface RoleTier { tier: number; name: string; capital: number; label: string; tools: string[] }
export interface RoleCatalogItem {
  id: string; name: string; short: string; badge: string; tagline: string; accent: string
  tiers: RoleTier[]; redlines: string[]
}
export interface ComplianceCheck { key: string; label: string; value: string; status: 'ok' | 'warn' | 'breach'; hint: string }

export interface FutureRow {
  code: string; name: string; price: number; basis_pct: number; mult: number; margin_rate: number
  qty: number; avg_price: number; unrealized_pnl: number; notional: number
}
export interface OptionRow {
  oid: number; underlying: string; kind: 'CALL' | 'PUT'; strike: number; qty: number
  entry_px: number; cur_px: number; delta: number; rem_days: number; pnl: number
}
export interface ShortRow {
  symbol: string; name: string; qty: number; avg_price: number; cur_price: number; pnl: number; margin: number
}
export interface EtfMetrics {
  code: string; name: string; benchmark: string; iopv_ret_pct: number; port_ret_pct: number
  daily_dev_pct: number; ann_te_pct: number; covered_pct: number; cash_drag_pct: number
  alarm_level: number; alarm_cn: string; te_yellow: number; te_red: number; ann_te_red: number
  blocked: { symbol: string; name: string; reason: string }[]
  pcf_cash_sub: boolean; warn_count: number; weights: Record<string, number>
}
export interface DerivativesSnap {
  net_equity: number; stock_ratio_pct: number; net_exposure_pct: number; hedge_ratio_pct: number
  futures: FutureRow[]; options: OptionRow[]; shorts: ShortRow[]
  margin_loan: number; maintenance_ratio: number | null
  repo_balance: number; bond_balance: number; cb_balance: number
  lent_shares: Record<string, number>; yield_earned: number; interest_paid: number
  etf: EtfMetrics
  log: { date: string; time: string; kind: string; detail: string }[]
}

export interface LPCohortRow {
  code: string; name: string; aum: number; lockup_days: number; mood: number
  panic_dd_pct: number; net_flow_today: number; note: string
}
export interface BridgeRow { lid: number; principal: number; accrued_interest: number; days_left: number; due_day: number; defaulted: boolean }
export interface FundingSnap {
  mode: 'lp' | 'leverage' | 'prop'
  nav: number; high_water_mark: number; drawdown_pct: number; peer_rank_pct: number
  ic_pressure: number; ic_directives: { day: number; date: string; severity: string; msg: string }[]
  mgmt_fee_earned: number; carry_earned: number
  lps: LPCohortRow[]
  leverage: {
    own_equity: number; own_nav: number; peizi_principal: number; peizi_annual_rate_pct: number
    warn_ratio: number; liq_ratio: number; daily_interest_est: number; total_funding_cost: number
    bridges: BridgeRow[]
  }
  events: { day: number; date: string; level: string; title: string; detail: string }[]
}

export interface QuantStrategyRow {
  sid: string; name: string; desc: string; status: 'RUNNING' | 'PAUSED' | 'THROTTLED' | 'RETIRED'
  retire_reason: string; universe: string; signal: string; skip_midday_lull: boolean; exclude_st: boolean
  max_surv_tier: number; entry_threshold: number; take_profit_pct: number; stop_loss_pct: number
  time_stop_min: number; signal_reverse_exit: boolean; eod_flatten: boolean
  profit_lock_seal: boolean; risk_lock_days: number; max_positions: number; budget_pct: number; max_dd_pct: number
  trades: number; wins: number; win_rate_pct: number; realized_pnl: number; dd_pct: number
  orders_today: number; spoof_blocks: number
}
export interface QuantSnap {
  hft: { day_orders: number; day_limit: number; rate_1s: number; rate_1s_limit: number; pct_day: number }
  presets: { key: string; name: string; desc: string }[]
  strategies: QuantStrategyRow[]
  locks: { symbol: string; name: string; mode: string; reason: string; until_day: number | null }[]
  log: { time: string; date: string; sid: string; stage: string; msg: string }[]
}

export interface MarketMakerSnap {
  auto_quote: boolean; half_spread_bps: number; coverage_pct: number; target_coverage_pct: number
  rebate_earned: number; toxicity_alerts: number; net_pos_cny: number
  symbols: { symbol: string; name: string; price: number; pos_shares: number; pos_val: number; toxicity: number }[]
}

export interface DebriefCard {
  day: number; date: string; role_name: string; score: number; grade: string
  nav: number; dd_pct: number; breach_count: number; fills_today: number; lines: string[]
}

export interface Workbench {
  role: {
    id: string; name: string; short: string; badge: string; tagline: string; accent: string
    tier: number; tier_info: RoleTier; public_fund_style: 'equity' | 'mixed'
    unlocked_tools: string[]; redlines: string[]
  }
  roles_catalog: RoleCatalogItem[]
  tools_catalog: Record<string, { name: string; cat: string; desc: string }>
  compliance: {
    role_id: string; tier: number; breach_count: number; style_drift: boolean
    checks: ComplianceCheck[]; stock_pct: number; liq_pct: number
  }
  derivatives: DerivativesSnap
  funding: FundingSnap
  quant: QuantSnap
  market_maker: MarketMakerSnap
  guidance: {
    enabled: boolean
    tips: { id: string; level: string; title: string; body: string }[]
    quests: { id: string; stage: string; title: string; done: boolean }[]
    glossary: { term: string; cat: string; explain: string }[]
    debriefs: DebriefCard[]
  }
}
