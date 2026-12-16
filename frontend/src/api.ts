import type {
  AbnormalMonitorResponse,
  AccountSnapshot,
  AccountTcaResponse,
  AlertMetric,
  AlertRuleRecord,
  AlgoTaskRecord,
  AlphaRankResponse,
  ArenaHistoryResponse,
  ArenaStatusResponse,
  AuctionStateResponse,
  AuditEventRecord,
  BacktestOptimizeResponse,
  BacktestResponse,
  BacktestStrategy,
  BasketOrderResponse,
  CapitalFlowResponse,
  CashFlowItem,
  CatalystShockResponse,
  CatalystType,
  ChartPatternsResponse,
  ChipProfileResponse,
  CircuitBreakerStatusResponse,
  CompanyFinancialsResponse,
  ComplianceReportResponse,
  CorporateActionPreviewResponse,
  CorrelationFidelityResponse,
  CorrelationMatrixResponse,
  EmotionCycleResponse,
  ExecutionQualityResponse,
  ExecutionSimResponse,
  FillRecord,
  HotRankResponse,
  HydrateHotStocksResponse,
  ImpactCurveResponse,
  ImpactMatrixResponse,
  IntradayPoint,
  IntradayRegimeProfileResponse,
  KeyLevelsResponse,
  KlineBar,
  KlineCampaignResponse,
  LiquidityProfile,
  LiveMarketWindResponse,
  LiveNewsItem,
  LiveOrderbookRadarResponse,
  MarginAndLhbResponse,
  MarginLiquidationResponse,
  MarginStatusResponse,
  MarketAttentionResponse,
  MarketBreadthSnapshot,
  MarketKlineAuditResponse,
  MarketMainlineResponse,
  MarketTacticalScannerResponse,
  MarketMode,
  ModelLogItem,
  MonteCarloResponse,
  MtfConfluenceResponse,
  OrbScannerResponse,
  OrderbookFidelityResponse,
  OrderflowFootprintResponse,
  OrderflowTacticalResponse,
  OrderPreviewResponse,
  OrderRecord,
  OrderType,
  PairsAnalyzeResponse,
  PortfolioAttributionResponse,
  PortfolioBacktestResponse,
  PortfolioOptimizeResponse,
  PortfolioStressTestResponse,
  QuantFactorsResponse,
  RadarAlertsResponse,
  RealismHealResponse,
  FidelityHistoryResponse,
  RealismHistoryResponse,
  RealismScorecardResponse,
  RebalanceResponse,
  RecordingSessionSummary,
  RecordingStatusResponse,
  RrgResponse,
  ScenarioType,
  ScreenerResponse,
  SearchResult,
  SectorContagionResponse,
  SectorFlowsResponse,
  SecurityStatusResponse,
  ShortBookResponse,
  ShortlineRadarResponse,
  Side,
  SimCalibrationReportResponse,
  SimCapitalFlowResponse,
  SimLhbResponse,
  SimMarketBreadthResponse,
  SimulateDaysResponse,
  SmartOrderSizeResponse,
  StockCalendarResponse,
  StockMicrostructureResponse,
  StockRegimeResponse,
  StockVolumeProfileResponse,
  StreakLadderResponse,
  StylizedFactsResponse,
  SubAccountsListResponse,
  SubAccountSummary,
  SurveillanceStatusResponse,
  SystemMetricsResponse,
  SystemStatus,
  TacticalPlayType,
  TapeFidelityResponse,
  TradingJournalResponse,
  TrainerHistoryResponse,
  TrainerPatternFocus,
  TrainerSessionResponse,
  WalkForwardResponse,
  WebhookDeliveryRecord,
  WebhookRecord,
} from './types';

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStatus: () => req<SystemStatus>('/api/v1/status'),

  searchStocks: (q: string) =>
    req<{ results: SearchResult[] }>(`/api/v1/market/search?q=${encodeURIComponent(q)}`),

  addAndSelectStock: (symbol: string) =>
    req<{ meta: any; orderbook: any }>(`/api/v1/market/watchlist/${encodeURIComponent(symbol)}`, {
      method: 'POST',
    }),

  removeWatchlistStock: (symbol: string) =>
    req<{ removed: string; active_symbol: string; watchlist_count: number }>(
      `/api/v1/market/watchlist/${encodeURIComponent(symbol)}`,
      { method: 'DELETE' },
    ),

  selectStock: (symbol: string) =>
    req<{ active_symbol: string }>(`/api/v1/market/active/${encodeURIComponent(symbol)}`, {
      method: 'POST',
    }),

  getIntraday: (symbol: string) =>
    req<{ symbol: string; prev_close: number; points: IntradayPoint[] }>(
      `/api/v1/market/intraday/${encodeURIComponent(symbol)}`,
    ),

  getIntraday5D: (symbol: string) =>
    req<import('./types').Intraday5DResponse>(
      `/api/v1/market/intraday-5d/${encodeURIComponent(symbol)}`,
    ),

  getBoardSealTrace: (symbol: string) =>
    req<{
      symbol: string;
      name: string;
      board_state: string;
      broken_board_count: number;
      cur_seal_lots: number;
      peak_seal_lots: number;
      seal_delta_lots_per_min: number;
      risk_label: string;
      points: NonNullable<import('./types').OrderBookSnapshot['seal_trace']>;
    }>(`/api/v1/market/board-seal-trace/${encodeURIComponent(symbol)}`),

  getIndexIntraday: (symbol: string) =>
    req<{ symbol: string; meta: any; points: IntradayPoint[] }>(
      `/api/v1/market/index-intraday/${encodeURIComponent(symbol)}`,
    ),

  getKlines: (symbol: string, period: Exclude<import('./types').ChartTab, 'intraday' | '5d'>) =>
    req<{ symbol: string; period: string; bars: KlineBar[] }>(
      `/api/v1/market/klines/${encodeURIComponent(symbol)}?period=${period}`,
    ),

  getFinancials: (symbol: string) =>
    req<CompanyFinancialsResponse>(`/api/v1/market/financials/${encodeURIComponent(symbol)}`),

  getLiveNews: (limit = 25) =>
    req<{ items: LiveNewsItem[] }>(`/api/v1/market/news?limit=${limit}`),

  getMarketBreadth: (limit = 16) =>
    req<MarketBreadthSnapshot>(`/api/v1/market/breadth?limit=${limit}`),

  getCapitalFlow: (symbol: string, days = 10) =>
    req<CapitalFlowResponse>(`/api/v1/market/capital-flow/${encodeURIComponent(symbol)}?days=${days}`),

  getMarginAndLhb: (symbol: string) =>
    req<MarginAndLhbResponse>(`/api/v1/market/lhb-margin/${encodeURIComponent(symbol)}`),

  createConditionalOrder: (payload: {
    symbol: string;
    side: Side;
    trigger_op: 'GTE' | 'LTE';
    trigger_price: number;
    quantity: number;
    order_type?: OrderType;
    limit_price?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/conditional', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createTwapOrder: (payload: {
    symbol: string;
    side: Side;
    total_quantity: number;
    slices: number;
    interval_sec: number;
    order_type?: OrderType;
    limit_price?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/twap', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createOcoOrder: (payload: {
    symbol: string;
    quantity: number;
    take_profit_price: number;
    stop_loss_price: number;
    order_type?: OrderType;
    note?: string;
  }) =>
    req<{ tasks: AlgoTaskRecord[] }>('/api/v1/algo/oco', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createPovOrder: (payload: {
    symbol: string;
    side: Side;
    total_quantity: number;
    participation_rate_pct: number;
    max_slice_lots?: number;
    order_type?: OrderType;
    limit_price?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/pov', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createTrailingStopOrder: (payload: {
    symbol: string;
    side: Side;
    quantity: number;
    trail_pct: number;
    activation_price?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/trailing-stop', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createVwapOrder: (payload: {
    symbol: string;
    side: Side;
    total_quantity: number;
    slices: number;
    interval_sec: number;
    profile?: 'ASHARE_U' | 'FRONT_LOADED' | 'BACK_LOADED';
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/vwap', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createGridOrder: (payload: {
    symbol: string;
    lower_price: number;
    upper_price: number;
    grid_levels: number;
    shares_per_grid: number;
    max_total_trades?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/grid', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createSniperOrder: (payload: {
    symbol: string;
    side: Side;
    total_quantity: number;
    limit_price: number;
    max_slice_lots?: number;
    min_sweep_lots?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/sniper', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createBoardSniperOrder: (payload: {
    symbol: string;
    mode: 'SWEEP_BOARD' | 'RESEAL_SNIPER';
    quantity: number;
    trigger_pct_of_limit?: number;
    max_ask_lots_to_fire?: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/board-sniper', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  cancelAlgoTask: (taskId: string) =>
    req<AlgoTaskRecord>(`/api/v1/algo/tasks/${encodeURIComponent(taskId)}`, {
      method: 'DELETE',
    }),

  modifyAlgoTask: (taskId: string, triggerPrice: number) =>
    req<AlgoTaskRecord>(`/api/v1/algo/tasks/${encodeURIComponent(taskId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ trigger_price: triggerPrice }),
    }),

  previewOrder: (payload: {
    symbol: string;
    side: Side;
    order_type: OrderType;
    price?: number;
    quantity: number;
    use_margin?: boolean;
  }) =>
    req<OrderPreviewResponse>('/api/v1/orders/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  placeOrder: (payload: {
    symbol: string;
    side: Side;
    order_type: OrderType;
    price?: number;
    quantity: number;
    display_quantity?: number;
    use_margin?: boolean;
    stp_mode?: 'REJECT_NEW' | 'CANCEL_RESTING' | 'DECREMENT_AND_CANCEL';
    source?: string;
    reason?: string;
  }) =>
    req<OrderRecord>('/api/v1/orders', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  replaceOrder: (orderId: string, newPrice: number, newQuantity?: number) =>
    req<OrderRecord>(`/api/v1/orders/${encodeURIComponent(orderId)}/replace`, {
      method: 'POST',
      body: JSON.stringify({ new_price: newPrice, new_quantity: newQuantity }),
    }),

  cancelOrder: (orderId: string) =>
    req<OrderRecord>(`/api/v1/orders/${encodeURIComponent(orderId)}`, {
      method: 'DELETE',
    }),

  cancelAllOrders: (symbol?: string) =>
    req<{ cancelled_count: number }>(
      `/api/v1/orders${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ''}`,
      { method: 'DELETE' },
    ),

  simControl: (payload: {
    mode?: MarketMode;
    paused?: boolean;
    speed?: number;
    liquidity_profile?: LiquidityProfile;
    scenario?: ScenarioType;
    symbol?: string;
    step_ticks?: number;
    allow_live_after_hours?: boolean;
    t_plus_1_enabled?: boolean;
    price_cage_enabled?: boolean;
    risk_enabled?: boolean;
    max_single_position_pct?: number;
    max_daily_loss_pct?: number;
    latency_ms?: number;
    jump_session?:
      | 'OPEN_AUCTION'
      | 'OPEN_AUCTION_PRE_LOCK'
      | 'OPEN_AUCTION_LOCKED'
      | 'MORNING'
      | 'AFTERNOON'
      | 'CLOSE_AUCTION'
      | 'AFTER_HOURS';
    clone_live_to_sim?: boolean;
  }) =>
    req<SystemStatus>('/api/v1/sim/control', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  advanceTradingDay: (completeDay = true, startInAuction = false) =>
    req<{ trading_day: number; account: AccountSnapshot }>(
      `/api/v1/account/next-day?complete_day=${completeDay ? 'true' : 'false'}&start_in_auction=${startInAuction ? 'true' : 'false'}`,
      {
        method: 'POST',
      },
    ),

  resetAccount: (initialCash: number, minCommission?: number) =>
    req<AccountSnapshot>('/api/v1/account/reset', {
      method: 'POST',
      body: JSON.stringify({
        initial_cash: initialCash,
        min_commission: minCommission,
      }),
    }),

  getCashFlows: () => req<{ items: CashFlowItem[] }>('/api/v1/account/cashflows'),

  getAgentLogs: () =>
    req<{ demo_bot_enabled: boolean; demo_bot_symbol: string; logs: ModelLogItem[] }>(
      '/api/v1/agent/logs',
    ),

  toggleDemoBot: (enabled: boolean, symbol?: string) =>
    req<{ demo_bot_enabled: boolean; demo_bot_symbol: string }>('/api/v1/agent/demo-bot', {
      method: 'POST',
      body: JSON.stringify({ enabled, symbol }),
    }),

  getArenaStatus: () => req<ArenaStatusResponse>('/api/v1/arena/status'),

  getArenaHistory: () => req<ArenaHistoryResponse>('/api/v1/arena/history'),

  toggleArenaBot: (botId: string, enabled: boolean, symbol?: string) =>
    req<ArenaStatusResponse>('/api/v1/arena/toggle', {
      method: 'POST',
      body: JSON.stringify({ bot_id: botId, enabled, symbol }),
    }),

  configureArenaBot: (payload: {
    bot_id: string;
    aggressiveness?: number;
    max_position_pct?: number;
    focus_symbol?: string;
  }) =>
    req<ArenaStatusResponse>('/api/v1/arena/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  resetArena: (botId?: string) =>
    req<ArenaStatusResponse>(`/api/v1/arena/reset${botId ? `?bot_id=${encodeURIComponent(botId)}` : ''}`, {
      method: 'POST',
    }),

  stepArena: () =>
    req<ArenaStatusResponse>('/api/v1/arena/step', {
      method: 'POST',
    }),

  runBacktest: (payload: {
    symbol: string;
    strategy: BacktestStrategy;
    period?: '1d' | '60m' | '30m';
    initial_cash?: number;
    slippage_bps?: number;
    stop_loss_pct?: number;
    take_profit_pct?: number;
    volume_impact_enabled?: boolean;
    max_bar_participation_pct?: number;
    params?: Record<string, number>;
  }) =>
    req<BacktestResponse>('/api/v1/backtest/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  optimizeBacktest: (payload: {
    symbol: string;
    strategy: BacktestStrategy;
    period?: '1d' | '60m' | '30m';
    slippage_bps?: number;
    metric?: 'sharpe_ratio' | 'total_return_pct' | 'calmar_ratio' | 'sortino_ratio' | 'alpha_pct';
    top_n?: number;
  }) =>
    req<BacktestOptimizeResponse>('/api/v1/backtest/optimize', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  runWalkForward: (payload: {
    symbol: string;
    strategy: BacktestStrategy;
    period?: '1d' | '60m' | '30m';
    slippage_bps?: number;
    folds?: number;
    metric?: 'sharpe_ratio' | 'sortino_ratio' | 'calmar_ratio' | 'total_return_pct' | 'alpha_pct';
  }) =>
    req<WalkForwardResponse>('/api/v1/backtest/walk-forward', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  runMonteCarlo: (payload: {
    symbol: string;
    strategy: BacktestStrategy;
    period?: '1d' | '60m' | '30m';
    slippage_bps?: number;
    simulations?: number;
    ruin_threshold_pct?: number;
  }) =>
    req<MonteCarloResponse>('/api/v1/backtest/monte-carlo', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // ==================== Quant Research Lab (Alpha Rank / RRG / Pairs / ORB / Streak Ladder / Journal) ====================
  getAlphaRank: (
    preset: 'BALANCED_ALPHA' | 'MOMENTUM_LEADER' | 'LOW_VOL_DEFENSIVE' | 'MICROSTRUCTURE_FLOW' = 'BALANCED_ALPHA',
    topK = 5,
  ) =>
    req<AlphaRankResponse>('/api/v1/market/alpha-rank', {
      method: 'POST',
      body: JSON.stringify({ preset, top_k: topK }),
    }),

  getRrg: (lookbackDays = 80) =>
    req<RrgResponse>('/api/v1/market/rrg', {
      method: 'POST',
      body: JSON.stringify({ lookback_days: lookbackDays }),
    }),

  analyzePairs: (symbolA: string, symbolB: string, lookbackDays = 60) =>
    req<PairsAnalyzeResponse>('/api/v1/market/pairs/analyze', {
      method: 'POST',
      body: JSON.stringify({ symbol_a: symbolA, symbol_b: symbolB, lookback_days: lookbackDays }),
    }),

  getOrbScanner: () => req<OrbScannerResponse>('/api/v1/market/orb-scanner'),

  getStreakLadder: () => req<StreakLadderResponse>('/api/v1/market/streak-ladder'),

  getTradingJournal: () => req<TradingJournalResponse>('/api/v1/account/journal'),

  smartOrderSize: (payload: {
    symbol: string;
    side: Side;
    risk_budget_pct?: number;
    stop_loss_pct?: number;
    take_profit_pct?: number;
    max_slippage_bps?: number;
    max_book_participation_pct?: number;
    target_notional_rmb?: number;
    use_margin?: boolean;
    source_mode?: 'AUTO' | 'SIM' | 'LIVE';
  }) =>
    req<SmartOrderSizeResponse>('/api/v1/orders/smart-size', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getImpactCurve: (symbol: string, sourceMode: 'SIM' | 'LIVE' = 'SIM') =>
    req<ImpactCurveResponse>(
      `/api/v1/market/impact-curve/${encodeURIComponent(symbol)}?source_mode=${sourceMode}`,
    ),

  optimizePortfolio: (
    objective: 'MAX_SHARPE' | 'MIN_VOLATILITY' | 'RISK_PARITY' | 'MAX_DIVERSIFICATION' = 'RISK_PARITY',
  ) =>
    req<PortfolioOptimizeResponse>('/api/v1/portfolio/optimize', {
      method: 'POST',
      body: JSON.stringify({ objective, lookback_days: 90 }),
    }),

  rebalancePortfolio: (
    targetWeights: Record<string, number>,
    dryRun = true,
    opts?: {
      weighting_mode?: 'CUSTOM' | 'EQUAL_WEIGHT' | 'INVERSE_VOL' | 'ALPHA_SCORE';
      cash_reserve_pct?: number;
      liquidate_unlisted?: boolean;
    },
  ) =>
    req<RebalanceResponse>('/api/v1/portfolio/rebalance', {
      method: 'POST',
      body: JSON.stringify({
        weighting_mode: opts?.weighting_mode ?? 'CUSTOM',
        target_weights: targetWeights,
        cash_reserve_pct: opts?.cash_reserve_pct ?? 5.0,
        liquidate_unlisted: opts?.liquidate_unlisted ?? false,
        dry_run: dryRun,
      }),
    }),

  // ==================== Main-Force K-Line Campaign & Multi-Day Simulation ====================
  getKlineCampaign: (symbol: string) =>
    req<KlineCampaignResponse>(`/api/v1/market/kline-campaign/${encodeURIComponent(symbol)}`),

  setKlineCampaignStage: (symbol: string, stage: string) =>
    req<KlineCampaignResponse>('/api/v1/sim/kline-campaign/stage', {
      method: 'POST',
      body: JSON.stringify({ symbol, stage }),
    }),

  simulateDays: (days: number, symbols: string[] = [], advanceAccountDay = true) =>
    req<SimulateDaysResponse>('/api/v1/sim/simulate-days', {
      method: 'POST',
      body: JSON.stringify({ days, symbols, advance_account_day: advanceAccountDay }),
    }),

  getMarketKlineAudit: (symbols?: string[]) =>
    req<MarketKlineAuditResponse>(
      `/api/v1/sim/market-kline-audit${symbols && symbols.length ? `?symbols=${encodeURIComponent(symbols.join(','))}` : ''}`,
    ),

  getMainlineRotation: () => req<MarketMainlineResponse>('/api/v1/market/mainline-rotation'),

  // ==================== Intraday Tactical Orderflow, Auction, Catalyst, CYQ, Sim LHB ====================
  getMarketTacticalScanner: (limit = 26) =>
    req<MarketTacticalScannerResponse>(`/api/v1/market/tactical-scanner?limit=${limit}`),

  getTacticalOrderflow: (symbol: string) =>
    req<OrderflowTacticalResponse>(`/api/v1/market/tactical-orderflow/${encodeURIComponent(symbol)}`),

  triggerTacticalPlay: (symbol: string, playType: TacticalPlayType, durationTicks = 20) =>
    req<OrderflowTacticalResponse>('/api/v1/sim/tactical-play', {
      method: 'POST',
      body: JSON.stringify({ symbol, play_type: playType, duration_ticks: durationTicks }),
    }),

  getAuctionState: (symbol: string) =>
    req<AuctionStateResponse>(`/api/v1/market/auction-state/${encodeURIComponent(symbol)}`),

  injectCatalyst: (payload: {
    symbol: string;
    catalyst_type: CatalystType;
    intensity?: number;
    headline?: string;
    propagate_to_sector?: boolean;
  }) =>
    req<CatalystShockResponse>('/api/v1/sim/catalyst', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getChipProfile: (symbol: string, bins = 44, asOf?: string) => {
    const qs = new URLSearchParams({ bins: String(bins) });
    if (asOf) qs.set('as_of', asOf);
    return req<ChipProfileResponse>(`/api/v1/market/chip-profile/${encodeURIComponent(symbol)}?${qs.toString()}`);
  },

  getSimLhb: (symbol: string) =>
    req<SimLhbResponse>(`/api/v1/market/sim-lhb/${encodeURIComponent(symbol)}`),

  // ==================== Exchange Manipulation Surveillance ====================
  getSurveillance: () => req<SurveillanceStatusResponse>('/api/v1/compliance/surveillance'),

  configureSurveillance: (payload: {
    enabled?: boolean;
    enforcement_enabled?: boolean;
    strict_mode?: boolean;
    acknowledge_and_reset?: boolean;
  }) =>
    req<SurveillanceStatusResponse>('/api/v1/compliance/surveillance/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // ==================== 6-Pillar Realism Scorecard, Self-Healer & Fidelity ====================
  getRealismScorecard: (refreshLive = false, symbols?: string[]) => {
    const qs = new URLSearchParams();
    qs.set('refresh_live', refreshLive ? 'true' : 'false');
    if (symbols && symbols.length) qs.set('symbols', symbols.join(','));
    return req<RealismScorecardResponse>(`/api/v1/sim/realism-scorecard?${qs.toString()}`);
  },

  healSimRealism: (symbols?: string[]) =>
    req<RealismHealResponse>(
      `/api/v1/sim/realism-heal${symbols && symbols.length ? `?symbols=${encodeURIComponent(symbols.join(','))}` : ''}`,
      { method: 'POST' },
    ),

  getRealismHistory: (runWatchdogNow = false) =>
    req<RealismHistoryResponse>(
      `/api/v1/sim/realism-history?run_watchdog_now=${runWatchdogNow ? 'true' : 'false'}`,
    ),

  configureRealismAutoHeal: (payload: {
    enabled?: boolean;
    drift_threshold_score?: number;
    interval_sec?: number;
  }) =>
    req<RealismHistoryResponse>('/api/v1/sim/realism-auto-heal/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getOrderbookFidelity: (refreshLive = false) =>
    req<OrderbookFidelityResponse>(
      `/api/v1/sim/orderbook-fidelity?refresh_live=${refreshLive ? 'true' : 'false'}`,
    ),

  getTapeFidelity: (refreshLive = false) =>
    req<TapeFidelityResponse>(
      `/api/v1/sim/tape-fidelity?refresh_live=${refreshLive ? 'true' : 'false'}`,
    ),

  // ==================== Shortline Radar, Emotion Cycle & Impact Matrix ====================
  getShortlineRadar: (symbol?: string, limit = 60) => {
    const qs = new URLSearchParams();
    qs.set('limit', String(limit));
    if (symbol) qs.set('symbol', symbol);
    return req<ShortlineRadarResponse>(`/api/v1/market/shortline-radar?${qs.toString()}`);
  },

  getEmotionCycle: () => req<EmotionCycleResponse>('/api/v1/market/emotion-cycle'),

  computeImpactMatrix: (orderRmb = 1_000_000, hydrateRealVolume = false) =>
    req<ImpactMatrixResponse>('/api/v1/market/impact-matrix', {
      method: 'POST',
      body: JSON.stringify({ order_rmb: orderRmb, hydrate_real_volume: hydrateRealVolume }),
    }),

  // ==================== Margin / Shorting / Sub-Accounts / Stress Test / Circuit Breaker / TCA ====================
  getMarginStatus: () => req<MarginStatusResponse>('/api/v1/account/margin'),

  configureMargin: (enabled: boolean, maxLeverage = 2.0, annualRatePct = 8.35) =>
    req<MarginStatusResponse>('/api/v1/account/margin/config', {
      method: 'POST',
      body: JSON.stringify({ enabled, max_leverage: maxLeverage, annual_rate_pct: annualRatePct }),
    }),

  repayMarginDebt: (amount: number) =>
    req<MarginStatusResponse>('/api/v1/account/margin/repay', {
      method: 'POST',
      body: JSON.stringify({ amount }),
    }),

  getShortPositions: () => req<ShortBookResponse>('/api/v1/margin/shorts'),

  shortSell: (symbol: string, quantity: number, price?: number) =>
    req<any>('/api/v1/margin/short-sell', {
      method: 'POST',
      body: JSON.stringify({
        symbol,
        quantity,
        order_type: price ? 'LIMIT' : 'BEST_5_IOC',
        price,
      }),
    }),

  buyToCover: (symbol: string, quantity: number, price?: number) =>
    req<any>('/api/v1/margin/buy-to-cover', {
      method: 'POST',
      body: JSON.stringify({
        symbol,
        quantity,
        order_type: price ? 'LIMIT' : 'BEST_5_IOC',
        price,
      }),
    }),

  getAccount: () => req<AccountSnapshot>('/api/v1/account'),

  listOrders: (activeOnly = false) =>
    req<{ orders: OrderRecord[] }>(`/api/v1/orders?active_only=${activeOnly ? 'true' : 'false'}`),

  listFills: (limit = 120) => req<{ fills: FillRecord[] }>(`/api/v1/fills?limit=${limit}`),

  listSubAccounts: () => req<SubAccountsListResponse>('/api/v1/accounts'),

  createSubAccount: (accountId: string, label: string, initialCash = 1_000_000, marginEnabled = false) =>
    req<SubAccountSummary>('/api/v1/accounts', {
      method: 'POST',
      body: JSON.stringify({
        account_id: accountId,
        label,
        initial_cash: initialCash,
        margin_enabled: marginEnabled,
      }),
    }),

  activateSubAccount: (accountId: string) =>
    req<SubAccountsListResponse>(`/api/v1/accounts/${encodeURIComponent(accountId)}/activate`, {
      method: 'POST',
    }),

  deleteSubAccount: (accountId: string) =>
    req<{ deleted: string; accounts_count?: number }>(`/api/v1/accounts/${encodeURIComponent(accountId)}`, {
      method: 'DELETE',
    }),

  runStressTest: (shockPcts?: number[]) =>
    req<PortfolioStressTestResponse>('/api/v1/account/risk/stress-test', {
      method: 'POST',
      body: JSON.stringify({ shock_pcts: shockPcts }),
    }),

  getCircuitBreaker: () => req<CircuitBreakerStatusResponse>('/api/v1/account/circuit-breaker'),

  configureCircuitBreaker: (payload: {
    enabled?: boolean;
    kill_switch_active?: boolean;
    reset_trip?: boolean;
    max_daily_loss_pct?: number;
    max_drawdown_pct?: number;
    max_orders_per_minute?: number;
    auto_cancel_open_on_trip?: boolean;
    auto_pause_algos_on_trip?: boolean;
  }) =>
    req<CircuitBreakerStatusResponse>('/api/v1/account/circuit-breaker', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getAccountTca: () => req<AccountTcaResponse>('/api/v1/account/tca'),

  previewCorporateAction: (payload: {
    symbol: string;
    cash_per_10_shares: number;
    bonus_per_10_shares: number;
    holding_period: 'UNDER_1M' | '1M_TO_1Y' | 'OVER_1Y';
  }) =>
    req<CorporateActionPreviewResponse>('/api/v1/account/corporate-action/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  applyCorporateAction: (payload: {
    symbol: string;
    cash_per_10_shares: number;
    bonus_per_10_shares: number;
    holding_period: 'UNDER_1M' | '1M_TO_1Y' | 'OVER_1Y';
  }) =>
    req<any>('/api/v1/account/corporate-action', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // ==================== Orderbook Replay Recorder ====================
  getReplayStatus: () => req<RecordingStatusResponse>('/api/v1/replay/status'),
  listReplaySessions: () => req<{ sessions: RecordingSessionSummary[] }>('/api/v1/replay/sessions'),
  startReplayRecord: (symbol: string, note = '') =>
    req<RecordingStatusResponse>('/api/v1/replay/record/start', {
      method: 'POST',
      body: JSON.stringify({ symbol, note }),
    }),
  stopReplayRecord: () =>
    req<RecordingStatusResponse>('/api/v1/replay/record/stop', { method: 'POST' }),
  stepReplaySession: (sessionId: string, frameIndex = 0) =>
    req<any>(`/api/v1/replay/sessions/${encodeURIComponent(sessionId)}/step`, {
      method: 'POST',
      body: JSON.stringify({ frame_index: frameIndex }),
    }),

  getExecutionQuality: () => req<ExecutionQualityResponse>('/api/v1/account/execution-quality'),

  getPortfolioAttribution: () => req<PortfolioAttributionResponse>('/api/v1/account/portfolio-attribution'),

  getStylizedFacts: (refreshLive = false) =>
    req<StylizedFactsResponse>(`/api/v1/sim/stylized-facts?refresh_live=${refreshLive ? 'true' : 'false'}`),

  getCorrelationFidelity: (refreshLive = false) =>
    req<CorrelationFidelityResponse>(`/api/v1/sim/correlation-fidelity?refresh_live=${refreshLive ? 'true' : 'false'}`),

  getIntradayRegimeProfile: (refreshLive = false) =>
    req<IntradayRegimeProfileResponse>(`/api/v1/sim/intraday-regime-profile?refresh_live=${refreshLive ? 'true' : 'false'}`),

  getOrderflowFootprint: (symbol: string, limit = 200) =>
    req<OrderflowFootprintResponse>(`/api/v1/market/footprint/${encodeURIComponent(symbol)}?limit=${limit}`),

  getMtfConfluence: (symbol: string) =>
    req<MtfConfluenceResponse>(`/api/v1/market/mtf-confluence/${encodeURIComponent(symbol)}`),

  getChartPatterns: (symbol: string) =>
    req<ChartPatternsResponse>(`/api/v1/market/patterns/${encodeURIComponent(symbol)}`),

  getKeyLevels: (symbol: string) =>
    req<KeyLevelsResponse>(`/api/v1/market/key-levels/${encodeURIComponent(symbol)}`),

  runPortfolioBacktest: (payload: {
    symbols: string[];
    strategy: BacktestStrategy;
    period?: '1d' | '60m' | '30m';
    initial_cash?: number;
    slippage_bps?: number;
    stop_loss_pct?: number;
    take_profit_pct?: number;
    volume_impact_enabled?: boolean;
    max_bar_participation_pct?: number;
    params?: Record<string, number>;
  }) =>
    req<PortfolioBacktestResponse>('/api/v1/backtest/portfolio', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listAlerts: (symbol?: string) =>
    req<{ alerts: AlertRuleRecord[] }>(`/api/v1/alerts${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ''}`),

  createAlert: (payload: {
    symbol: string;
    metric: AlertMetric;
    threshold: number;
    one_shot?: boolean;
    note?: string;
  }) =>
    req<AlertRuleRecord>('/api/v1/alerts', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  deleteAlert: (alertId: string) =>
    req<{ deleted: string }>(`/api/v1/alerts/${encodeURIComponent(alertId)}`, { method: 'DELETE' }),

  rearmAlert: (alertId: string) =>
    req<AlertRuleRecord>(`/api/v1/alerts/${encodeURIComponent(alertId)}/rearm`, { method: 'POST' }),

  clearTriggeredAlerts: () =>
    req<{ cleared_count: number }>('/api/v1/alerts/triggered', { method: 'DELETE' }),

  evaluateAlerts: (symbol?: string) =>
    req<{ triggered_count: number; triggered: any[] }>(
      `/api/v1/alerts/evaluate${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ''}`,
      { method: 'POST' },
    ),

  getSubAccountsLeaderboard: () => req<SubAccountsListResponse>('/api/v1/accounts/leaderboard'),

  placeBasketOrder: (payload: {
    legs: Array<{
      symbol: string;
      side: Side;
      quantity?: number;
      target_notional_rmb?: number;
      order_type?: OrderType;
      price?: number;
    }>;
    dry_run?: boolean;
    atomic_precheck?: boolean;
    reason?: string;
  }) =>
    req<BasketOrderResponse>('/api/v1/orders/basket', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getSectorFlows: (boardType: 'INDUSTRY' | 'CONCEPT' = 'INDUSTRY', limit = 15) =>
    req<SectorFlowsResponse>(`/api/v1/market/sector-flows?board_type=${boardType}&limit=${limit}`),

  getHotRank: (limit = 50) =>
    req<HotRankResponse>(`/api/v1/market/hot-rank?limit=${limit}`),

  getSectorContagion: () =>
    req<SectorContagionResponse>('/api/v1/market/sector-contagion'),

  hydrateHotStocks: (payload: { limit?: number; cap_tiers?: string[]; add_to_watchlist?: boolean }) =>
    req<HydrateHotStocksResponse>('/api/v1/market/hydrate-hot-stocks', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  simulateExecutionSchedule: (payload: {
    symbol: string;
    side: Side;
    quantity: number;
    horizon_minutes?: number;
    slices?: number;
    urgency?: 'PASSIVE' | 'BALANCED' | 'URGENT';
  }) =>
    req<ExecutionSimResponse>('/api/v1/algo/simulate-schedule', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getComplianceReport: () => req<ComplianceReportResponse>('/api/v1/account/compliance-report'),

  checkMarginLiquidation: (payload: { threshold_pct?: number; target_ratio_pct?: number; dry_run?: boolean }) =>
    req<MarginLiquidationResponse>('/api/v1/account/margin/check-liquidation', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listAuditEvents: (limit = 40, severity?: string) =>
    req<{ events: AuditEventRecord[] }>(
      `/api/v1/audit/events?limit=${limit}${severity ? `&severity=${encodeURIComponent(severity)}` : ''}`,
    ),

  createPairsAlgo: (payload: {
    symbol_a: string;
    symbol_b: string;
    trigger_ratio_op: 'LTE' | 'GTE';
    trigger_ratio: number;
    action_on_trigger: 'BUY_A_SELL_B' | 'SELL_A_BUY_B' | 'BUY_A_ONLY' | 'BUY_B_ONLY';
    qty_a: number;
    qty_b: number;
    note?: string;
  }) =>
    req<AlgoTaskRecord>('/api/v1/algo/pairs', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getAbnormalMonitor: (symbol: string) =>
    req<AbnormalMonitorResponse>(`/api/v1/market/abnormal-monitor/${encodeURIComponent(symbol)}`),

  getMarketAttention: (symbol: string) =>
    req<MarketAttentionResponse>(`/api/v1/market/attention/${encodeURIComponent(symbol)}`),

  getStockVolumeProfile: (symbol: string) =>
    req<StockVolumeProfileResponse>(`/api/v1/market/volume-profile/${encodeURIComponent(symbol)}`),

  getSimCapitalFlow: (symbol: string) =>
    req<SimCapitalFlowResponse>(`/api/v1/market/sim-capital-flow/${encodeURIComponent(symbol)}`),

  getLiveWind: () => req<LiveMarketWindResponse>('/api/v1/market/live-wind'),

  syncLiveWind: (payload: { mirror_live_wind?: boolean; live_shadow_enabled?: boolean; shadow_strength?: number; refresh_now?: boolean }) =>
    req<LiveMarketWindResponse>('/api/v1/sim/sync-live-wind', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  syncLiveIntraday: (symbols?: string[]) =>
    req<any>('/api/v1/sim/sync-live-intraday', {
      method: 'POST',
      body: JSON.stringify({ symbols: symbols || [], skip_user_active: true }),
    }),

  calibrateFromLive: () =>
    req<any>('/api/v1/sim/calibrate-from-live', {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  calibrateCorrelations: () =>
    req<any>('/api/v1/sim/calibrate-correlations', {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  runMarketScreener: (payload: {
    min_change_pct?: number;
    max_change_pct?: number;
    min_obi_l5?: number;
    max_spread_bps?: number;
    cap_tiers?: string[];
    only_limit_up?: boolean;
    sort_by?: 'change_pct' | 'obi_l5' | 'turnover_rate' | 'turnover_amount' | 'market_cap_yi' | 'pe_ttm' | 'volume_ratio' | 'vpin_score' | 'band_1pct_rmb';
    descending?: boolean;
    limit?: number;
  }) =>
    req<ScreenerResponse>('/api/v1/market/screener', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  startLiveRecord: (symbol: string, note = '') =>
    req<RecordingStatusResponse>('/api/v1/live/record/start', {
      method: 'POST',
      body: JSON.stringify({ symbol, note }),
    }),

  stopLiveRecord: () =>
    req<any>('/api/v1/live/record/stop', { method: 'POST' }),

  listWebhooks: () => req<{ webhooks: WebhookRecord[] }>('/api/v1/webhooks'),

  registerWebhook: (payload: { url: string; events?: string[]; secret?: string; note?: string }) =>
    req<WebhookRecord>('/api/v1/webhooks', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  deleteWebhook: (webhookId: string) =>
    req<{ deleted: string }>(`/api/v1/webhooks/${encodeURIComponent(webhookId)}`, { method: 'DELETE' }),

  listWebhookDeliveries: (limit = 25) =>
    req<{ deliveries: WebhookDeliveryRecord[] }>(`/api/v1/webhooks/deliveries?limit=${limit}`),

  getSystemMetrics: () => req<SystemMetricsResponse>('/api/v1/metrics'),

  getStockMicrostructure: (symbol: string) =>
    req<StockMicrostructureResponse>(`/api/v1/market/microstructure/${encodeURIComponent(symbol)}`),

  getStockFactors: (symbol: string) =>
    req<QuantFactorsResponse>(`/api/v1/market/factors/${encodeURIComponent(symbol)}`),

  getStockCalendar: (symbol: string) =>
    req<StockCalendarResponse>(`/api/v1/market/calendar/${encodeURIComponent(symbol)}`),

  getStockRegime: (symbol: string) =>
    req<StockRegimeResponse>(`/api/v1/market/regime/${encodeURIComponent(symbol)}`),

  getCorrelationMatrix: (lookbackDays = 60, symbols: string[] = []) =>
    req<CorrelationMatrixResponse>('/api/v1/market/correlation-matrix', {
      method: 'POST',
      body: JSON.stringify({ lookback_days: lookbackDays, symbols }),
    }),

  getLiveOrderbookRadar: (limit = 15) =>
    req<LiveOrderbookRadarResponse>(`/api/v1/live/orderbook-radar?limit=${limit}`),

  getCalibrationReport: () =>
    req<SimCalibrationReportResponse>('/api/v1/sim/calibration-report'),

  getSimMarketBreadth: () =>
    req<SimMarketBreadthResponse>('/api/v1/market/sim-breadth'),

  getFidelityHistory: () =>
    req<FidelityHistoryResponse>('/api/v1/sim/fidelity-history'),

  getSecurityStatus: () =>
    req<SecurityStatusResponse>('/api/v1/security/status'),

  getMarketRadarAlerts: (limit = 24, category = 'ALL') =>
    req<RadarAlertsResponse>(`/api/v1/market/radar-alerts?limit=${limit}&category=${encodeURIComponent(category)}`),

  evaluateAlgos: () =>
    req<{ changed: boolean; tasks: AlgoTaskRecord[] }>('/api/v1/algo/evaluate', {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  startKlineTrainer: (payload: {
    mode?: 'HISTORY_BLIND' | 'MAINFORCE_SIM';
    pattern_focus?: TrainerPatternFocus;
    symbol?: string | null;
    bars_visible?: number;
    session_days?: number;
    initial_cash?: number;
  } = {}) =>
    req<TrainerSessionResponse>('/api/v1/trainer/start', {
      method: 'POST',
      body: JSON.stringify({
        mode: payload.mode ?? 'HISTORY_BLIND',
        pattern_focus: payload.pattern_focus ?? 'ANY',
        symbol: payload.symbol ?? null,
        bars_visible: payload.bars_visible ?? 42,
        session_days: payload.session_days ?? 20,
        initial_cash: payload.initial_cash ?? 1_000_000,
      }),
    }),

  trainerAction: (
    sessionId: string,
    action: 'BUY' | 'SELL' | 'HOLD' | 'FINISH',
    fraction = 1.0,
  ) =>
    req<TrainerSessionResponse>('/api/v1/trainer/action', {
      method: 'POST',
      body: JSON.stringify({
        session_id: sessionId,
        action,
        fraction,
      }),
    }),

  getKlineTrainer: (sessionId: string) =>
    req<TrainerSessionResponse>(`/api/v1/trainer/${encodeURIComponent(sessionId)}`),

  getKlineTrainerHistory: () =>
    req<TrainerHistoryResponse>('/api/v1/trainer/history'),

  // CSV Exports & AI Agent Sandbox Endpoints
  exportFillsCsvUrl: () => '/api/v1/account/export/fills.csv',
  exportCashflowsCsvUrl: () => '/api/v1/account/export/cashflows.csv',
  exportJournalCsvUrl: () => '/api/v1/account/export/journal.csv',
  getStockFidelity: (symbol: string, refreshLive = false) =>
    req<any>(`/api/v1/sim/stock-fidelity/${encodeURIComponent(symbol)}?refresh_live=${refreshLive ? 'true' : 'false'}`),
  healSingleStockRealism: (symbol: string) =>
    req<any>(`/api/v1/sim/realism-heal?symbols=${encodeURIComponent(symbol)}`, { method: 'POST' }),
  getAgentTools: () => req<{ tools: any[]; count?: number }>('/api/v1/agent/tools'),
  getAgentObservation: (symbol: string) =>
    req<any>(`/api/v1/agent/observation/${encodeURIComponent(symbol)}`),
  executeAgentTool: (modelId: string, toolName: string, args: Record<string, any> = {}) =>
    req<any>('/api/v1/agent/execute', {
      method: 'POST',
      body: JSON.stringify({ model_id: modelId, tool_name: toolName, arguments: args }),
    }),
};

export function fmtNum(n: number | undefined | null, digits = 2): string {
  if (n === undefined || n === null || Number.isNaN(n)) return '--';
  return n.toFixed(digits);
}

export function fmtMoney(n: number | undefined | null): string {
  if (n === undefined || n === null || Number.isNaN(n)) return '--';
  const abs = Math.abs(n);
  const sign = n < 0 ? '-' : '';
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(2)}万`;
  return `${sign}${abs.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtLots(lots: number | undefined | null): string {
  if (lots === undefined || lots === null) return '--';
  if (Math.abs(lots) >= 10000) return `${(lots / 10000).toFixed(2)}万`;
  return `${lots}`;
}

export function priceColorClass(price: number, ref: number): string {
  if (price > ref + 1e-6) return 'up';
  if (price < ref - 1e-6) return 'down';
  return 'flat';
}
