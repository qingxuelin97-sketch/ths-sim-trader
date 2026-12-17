"""Evidence base for every behavioural / microstructure parameter in simcore.

Each constant below is either (a) an exchange rule quoted from the rule text,
(b) an empirical regularity from the market-microstructure literature, or
(c) an explicitly labelled modelling assumption (ASSUMPTION) where no public
number exists.  Nothing in the engine should use a "magic" number that is not
traceable to this file.

Sources (short keys used in comments):
  [SSE-STAR-MON]  上海证券交易所《科创板股票异常交易实时监控细则（试行）》2019,
                  第十二至四十条（异常波动、虚假申报、拉抬打压、维持涨跌停、
                  自买自卖、监管措施；“较大/巨大/较高”的定量定义见第四十条）。
  [PROG-2025]     沪深北交易所《程序化交易管理实施细则》2025-07-07 施行：
                  单账户每秒申报+撤单≥300笔或全日≥20000笔认定为高频交易；
                  四类程序化异常：瞬时申报速率异常、频繁瞬时撤单、频繁拉抬打压、
                  短时间大额成交。
  [ST-2026]       沪深交易所修订交易规则，2026-07-06 起主板 ST/*ST 涨跌幅由 5%
                  调整为 10%；异常波动阈值由 ±12% 调整为 ±20%；单只风险警示股票
                  当日累计买入上限 50 万股不变。
  [SSE-YB-2017]   上交所统计年鉴：2017 年自然人投资者交易金额占 82.01%，
                  机构 14.76%；持股市值一般法人 61.53%、自然人 21.17%。
  [QUANT-2026]    上海证券报转引研究：量化私募约占流通市值 3%，贡献每日
                  30%–40% 成交额，小盘股中超过一半（第三方估算，非官方口径）。
  [TOTH-2011]     Tóth et al., "Anomalous price impact and the critical nature of
                  liquidity", PRX 1, 021006 — metaorder impact I = Y·σ·sqrt(Q/V),
                  Y = O(1).
  [DONIER-2015]   Donier, Bonart, Mastromatteo, Bouchaud, "A fully consistent,
                  minimal model for non-linear market impact", QF 15(7) —
                  latent order book, V-shaped latent liquidity → square-root law.
  [BACRY-2015]    Bacry, Iuga, Lasnier, Lehalle, "Market impacts and the life
                  cycle of investors orders", MMS 4 — impact relaxes after the
                  metaorder to ≈ 2/3 of its peak.
  [MORO-2009]     Moro et al., "Market impact and trading profile of hidden
                  orders in stock markets", PRE 80 — post-execution reversion to
                  ≈ 0.5–0.7 of peak.
  [BOUCHAUD-2004] Bouchaud, Gefen, Potters, Wyart, "Fluctuations and response in
                  financial markets", QF 4 — propagator, power-law decay of the
                  impact of single trades.
  [EBK-2012]      Eisler, Bouchaud, Kockelkoren, "The price impact of order book
                  events: market orders, limit orders and cancellations", QF 12(9)
                  — price-changing limit orders / cancels have impact comparable
                  to market orders; non-price-changing ones much smaller.
  [CKS-2014]      Cont, Kukanov, Stoikov, "The price impact of order book events",
                  J. Fin. Econometrics 12(1) — mid change ≈ OFI / depth, i.e. the
                  same queue change matters less in a deep book.
  [GB-2016]       Gould & Bonart, "Queue imbalance as a one-tick-ahead price
                  predictor in a limit order book", MML 1 — P(next move up) is a
                  monotone, saturating function of best-queue imbalance.
  [STOIKOV-2018]  Stoikov, "The micro-price", QF 18(12).
  [CHEN-2019]     Chen, Gao, He, Jiang, Xiong, "Daily price limits and
                  destructive market behavior", J. Econometrics 208(1) — magnet
                  effect: buying accelerates as price approaches the limit in China.
  [SEASHOLES-2007] Seasholes & Wu, "Predictable behavior, profits, and attention",
                  JEF 14 — SSE limit-up hits attract attention-driven retail buying;
                  active traders buy on the limit day and sell the next day.
  [FENG-2005]     Feng & Seasholes, "Do investor sophistication and trading
                  experience eliminate behavioral biases?", Rev. Finance 9 —
                  disposition effect among Chinese individual investors.
  [CAPFLOW]       行业通行资金流向口径（按单笔成交金额）：小单 <4 万元，
                  中单 4–20 万元，大单 20–100 万元，超大单 ≥100 万元。
  [SW-2007]       = [SEASHOLES-2007] (key used in retail.py).
  [BH-2012]       Ben-David & Hirshleifer, "Are investors really reluctant to
                  realize their losses?", RFS 25(8) 2485–2532 — selling
                  propensity is V-shaped in the unrealised return, steeper on
                  the gain side.
  [KAUSTIA-2010]  Kaustia, "Prospect theory and the disposition effect", JFQA
                  45(3) — selling propensity jumps when the price returns to the
                  purchase price (break-even).
  [BARBER-2008]   Barber & Odean, "All that glitters", RFS 21(2) — individual
                  investors are net buyers of attention-grabbing stocks.
  [JSZZ-2025]     Jones, Shi, X. Zhang, X. Zhang, "Retail trading and return
                  predictability in China", JFQA 60(1) 68–104 — SSE account data
                  2016–2019: retail ≈ 85% of volume; small accounts chase daily
                  momentum, the largest retail accounts trade contrarian.
  [MARGIN-RULE]   沪深交易所融资融券交易实施细则及券商合同：维持担保比例低于
                  最低标准（通常 130%）且未按期补足时，券商强制平仓。
  [BMP-2002]      Bouchaud, Mézard, Potters, "Statistical properties of stock
                  order books", QF 2 — limit-order placement density decays as a
                  power law away from the best quote.
  [JIANCHI-2024]  证监会《上市公司股东减持股份管理暂行办法》2024-05-24 及沪深交易所
                  股东及董监高减持自律监管指引：大股东集中竞价/大宗交易减持须在首次
                  卖出前 15 个交易日预披露，每次区间不超过 3 个月；集中竞价任意连续
                  3 个月不超过总股本 1%（IPO 前股份亦同），大宗交易 2%；控股股东、
                  实控人破发、破净、分红不达标不得减持。
  [F10-2026]      东方财富 F10（股东研究/公司概况/股本结构/主要指标/分红融资）快照，
                  2026-12-16 抓取：data/holders/<sym>.json。
  [REAL-1D]       真实日K（data/kline_cache，前复权），近 120 个交易日：
                  日振幅均值/中位数/p90、开盘跳空、实体/振幅 → data/real_targets.json。
  [REAL-5M]       新浪财经 5 分钟K（data/real_intraday，约 21 个交易日，12 只股票
                  247 个股日）：成交量与波动的日内 U 型、高低点出现时段。
  [HOT-PRESENCE]  游资集中在每日少数个股（龙虎榜：涨停、大涨、消息股），多数股票多数
                  交易日没有游资；进出概率为 ASSUMPTION（见 (e) 节）。
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# (a) Exchange rules
# ---------------------------------------------------------------------------

# 申报数量/金额“较大”“巨大”与比例“较高” — [SSE-STAR-MON] 第四十条
LARGE_QTY = 300_000            # 较大：30 万股
LARGE_AMT = 3_000_000.0        # 较大：300 万元
HUGE_QTY = 1_000_000           # 巨大：100 万股
HUGE_AMT = 10_000_000.0        # 巨大：1000 万元
HIGH_SHARE = 0.30              # 比例较高：30%
CANCEL_RATIO_SPOOF = 0.50      # 累计撤单占累计申报 ≥50% — 第二十三、二十四条

# 拉抬打压：连续竞价任意 3 分钟、涨跌幅阈值（科创板原值 4%）— 第二十七条
PUMP_WINDOW_SEC = 180
PUMP_MOVE_STAR = 0.04
# 收盘集合竞价拉抬打压：涨跌幅 3%（科创板原值）— 第二十八条
CLOSE_AUCTION_MOVE_STAR = 0.03
# 开盘集合竞价：开盘价涨跌幅 5%（科创板原值）— 第二十六条
OPEN_AUCTION_MOVE_STAR = 0.05
# ASSUMPTION: 主板/北交所阈值按“本板涨跌幅 / 科创板涨跌幅”等比例折算。
# 维持涨跌停：占比较高且持续 10 分钟以上 — 第三十条
SUSTAIN_LIMIT_SEC = 600
# 自买自卖/互为对手方：成交量占全天 10% 以上 — 第三十三、三十四条
WASH_DAY_SHARE = 0.10

# 异常波动：连续 3 个交易日收盘价涨跌幅偏离值累计 — [SSE-STAR-MON] 第十二条（科创板 ±30%），
# 主板 ±20%（ST 自 2026-07-06 起亦为 ±20%，[ST-2026]）。
ABNORMAL_3D = {"MAIN": 0.20, "ST": 0.20, "STAR": 0.30, "CHINEXT": 0.30, "BSE": 0.40}
# 严重异常波动 — 第十三条：10 日 +100%/-50%，30 日 +200%/-70%
SEVERE_10D_UP, SEVERE_10D_DN = 1.00, -0.50
SEVERE_30D_UP, SEVERE_30D_DN = 2.00, -0.70

# 程序化交易 — [PROG-2025]
HFT_PER_SEC = 300
HFT_PER_DAY = 20_000

# 风险警示股票单账户当日累计买入上限 — [ST-2026]
ST_DAILY_BUY_CAP = 500_000

# 监管措施梯度 — [SSE-STAR-MON] 第三十七、三十八条（从轻到重）
MEASURES = ["口头警示", "书面警示", "列为重点监控账户", "限制账户交易"]

# ---------------------------------------------------------------------------
# (b) Empirical microstructure regularities
# ---------------------------------------------------------------------------

# Square-root law prefactor Y in I = Y·σ_daily·sqrt(Q/V_daily) — [TOTH-2011]
SQRT_LAW_Y = 0.75
# Fraction of peak impact remaining well after a metaorder ends — [BACRY-2015],[MORO-2009]
PERMANENT_FRACTION_TARGET = 0.62
# Two-speed memory of signed aggressive flow (latent-liquidity consumption,
# [DONIER-2015]).  Peak impact uses both; once the fast part is forgotten the
# slow part keeps PERMANENT_FRACTION_TARGET of the peak ([BACRY-2015]).
# ASSUMPTION: fast e-folding 30 min; slow e-folding ≈ 4 trading days.
IMPACT_MEMORY_SEC = 1800.0
IMPACT_SLOW_MEMORY_SEC = 4 * 14400.0
# Private information becomes public over a few days.  ASSUMPTION: 3 trading days.
INFO_DIFFUSION_PER_SEC = 1.0 / (3 * 14400.0)

# Queue-imbalance response (micro-price weighting) — [GB-2016],[STOIKOV-2018]
MICROPRICE_WEIGHT = 0.55
# Imbalance threshold beyond which short-horizon quants take liquidity — [GB-2016]
QUANT_IMBALANCE_TRIGGER = 0.62

# Magnet effect: distance to limit (as fraction of the limit band) at which
# buying accelerates — [CHEN-2019].  ASSUMPTION on the exact onset (last 20% of band).
MAGNET_ONSET = 0.80

# 资金流向单笔金额口径 — [CAPFLOW]
SMALL_ORDER_MAX = 40_000.0
MEDIUM_ORDER_MAX = 200_000.0
LARGE_ORDER_MAX = 1_000_000.0

# Participant turnover shares (targets for calibration, by stock style).
# Retail 82% (2017, [SSE-YB-2017]) has fallen as quant grew to 30–40% of turnover
# ([QUANT-2026]); institutions ≈ 10–15%.  ASSUMPTION on the split by style.
TURNOVER_SHARE_TARGET = {
    #           retail  quant  inst   hot
    "large":   (0.52,  0.22,  0.22,  0.04),
    "mid":     (0.58,  0.28,  0.10,  0.04),
    "small":   (0.55,  0.33,  0.04,  0.08),
}

# Intraday activity U-shape (relative intensity per half-hour bucket, 9:30→15:00).
# Typical A-share pattern: heavy first 30 min, trough around 11:00/13:30, rising
# into the close.  ASSUMPTION on exact weights (normalised in code).
INTRADAY_U = [2.10, 1.30, 1.00, 0.85, 0.95, 0.85, 0.90, 1.25]

# ---------------------------------------------------------------------------
# (c) Real intraday shape and daily range — [REAL-5M], [REAL-1D]
# ---------------------------------------------------------------------------
# Pooled over the 12-stock universe, 247 stock-days of 新浪 5-minute bars
# (tools/fetch_real_data.py → tools/real_targets.py → data/real_targets.json).
# 48 slots: 09:35 … 11:30, 13:05 … 15:00 (slot 0 includes the opening auction,
# slot 47 the closing auction).  The file is read at import when present; the
# literals below are the values measured on 2026-12-16 and serve as fallback.
_VOL_SHARE_FALLBACK = [
    11.693, 4.894, 3.709, 3.748, 3.067, 2.661, 2.565, 2.445, 2.122, 1.778, 1.715, 1.575, 1.747, 1.496, 1.454, 1.351,
    1.333, 1.229, 1.244, 1.203, 1.156, 1.374, 1.385, 1.33, 2.776, 1.742, 1.629, 1.622, 1.505, 1.437, 1.703, 1.432,
    1.348, 1.344, 1.342, 1.296, 1.54, 1.427, 1.446, 1.411, 1.34, 1.437, 1.618, 1.668, 1.963, 2.395, 3.262, 3.043]
_ABSR_FALLBACK = [
    0.232, 0.1196, 0.0975, 0.1193, 0.0975, 0.0886, 0.0941, 0.0816, 0.0727, 0.0697, 0.0645, 0.0617, 0.0714, 0.0552,
    0.0629, 0.0672, 0.0749, 0.0531, 0.0567, 0.0521, 0.0529, 0.0657, 0.0598, 0.0565, 0.1026, 0.0682, 0.0666, 0.0707,
    0.0669, 0.0623, 0.0608, 0.0598, 0.0591, 0.0399, 0.0534, 0.0532, 0.0549, 0.0605, 0.0512, 0.0524, 0.0541, 0.0494,
    0.0501, 0.0469, 0.0538, 0.0511, 0.0607, 0.0596]


def _load_real_targets() -> dict:
    import json
    from pathlib import Path
    p = Path(__file__).resolve().parent.parent / "data" / "real_targets.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


REAL_TARGETS = _load_real_targets()
_pooled = REAL_TARGETS.get("intraday_pooled", {})
INTRADAY_VOL_SHARE = _pooled.get("vol_share") or _VOL_SHARE_FALLBACK
INTRADAY_ABSR = _pooled.get("absr_over_range") or _ABSR_FALLBACK

# Latent-value variance per 5-minute slot ∝ (mean |r| in that slot)² — this puts
# ≈40% of the intraday variance in the first 30 minutes, which by the arcsine law
# reproduces the real share of daily highs/lows set in the first 30 minutes (45–48%).
_sq = [x * x for x in INTRADAY_ABSR]
INTRADAY_VAR_W = [x / sum(_sq) for x in _sq]

# Opening-auction share of daily volume (part of slot 0 that the auction itself
# produces).  ASSUMPTION ≈2% for A-shares (large caps 1–2%, small caps up to 3%).
OPEN_AUCTION_VOL_SHARE = 2.0
# Agent activity per slot (mean 1 over the continuous session).
_act = list(INTRADAY_VOL_SHARE)
_act[0] = max(_act[1], _act[0] - OPEN_AUCTION_VOL_SHARE)
INTRADAY_ACTIVITY = [x * len(_act) / sum(_act) for x in _act]

# Daily volatility regime: v_d = exp(s·z_d − s²), z_d AR(1) with persistence φ.
# Calibrated so that range dispersion (p90/mean ≈ 1.45–1.7) and range ACF(1)
# (0.25–0.5) match [REAL-1D]; see tools/calib_range.py.
VOL_REGIME_SD = 0.30
VOL_REGIME_PHI = 0.55
# Share of the stock's daily variance carried by the latent value (the rest comes
# from order-flow impact and microstructure).  Calibrated with tools/calib_range.py.
LATENT_VOL_FRACTION = 0.85
# Default overnight share of daily s.d. when a stock has no real target:
# real |gap| / σ ≈ 0.21–0.34 → gap s.d. ≈ 0.27–0.43 σ.
OVERNIGHT_SD_FRAC = 0.33
# Intraday sentiment swings (OU) e-folding time.  ASSUMPTION 30 min, matching the
# horizon of the real variance ratio used to size them (universe._noise_frac).
SENTIMENT_TAU_SEC = 1800.0
# Retail decision rate in the closing call auction relative to the base rate.
# Calibrated to the real share of volume in the last 10 minutes (≈6.3%, [REAL-5M]).
CLOSE_AUCTION_RETAIL_RATE = 2.4
# Market makers' quote centre: weight on the micro-price vs the fair-value (latent
# centre).  ASSUMPTION 0.6 — quotes follow the book but lean toward fair value, so a
# price displaced from value is corrected within minutes (large-tick stocks too).
MM_MICRO_WEIGHT = 0.45
# Tilt of liquidity-demand (aggressive) orders toward the latent centre: at most
# ±LATENT_FLOW_TILT on the buy probability when the price is far from consensus.
LATENT_FLOW_TILT = 0.3

# ---------------------------------------------------------------------------
# (d) Holders (股东) and 减持 — [JIANCHI-2024]
# ---------------------------------------------------------------------------
# [JIANCHI-2024] 证监会《上市公司股东减持股份管理暂行办法》(2024-05-24) and the SSE/SZSE
#   self-regulatory guidelines on shareholder sales: 15-trading-day pre-disclosure for
#   大股东 sales by bidding or block trade; ≤1% of total shares per rolling 3 months by
#   bidding (also for pre-IPO shares of smaller holders); 控股股东/实控人 barred when the
#   stock is below its IPO price (破发) or book value (破净) or dividends fall short.
# Base daily hazard that a non-state 大股东 announces a reduction plan at neutral prices.
# ASSUMPTION: several thousand plans a year across ~5,300 A-share companies ≈ 0.3–0.5
# plans per company-year; rises up to ×5 at 1-year highs and ×4 after a +45% month.
INSIDER_PLAN_HAZARD = 0.0008
# Price reaction to a reduction-plan announcement, in units of daily σ.  ASSUMPTION:
# announcements are read as supply ahead; size kept moderate (0.3–1.0 σ).
PLAN_ANNOUNCE_JUMP_SIGMA = (0.3, 1.0)
# Holders work sales at most this fraction of the last 5 minutes' volume.  ASSUMPTION.
HOLDER_PARTICIPATION = 0.15
# Free holders (<5%, 产业资本/PE/大户): minimum gain over cost before selling, 5-day
# run-up that activates selling, and the share of their stake they sell per day.
# ASSUMPTION — chosen so that a fast +20–30% move meets real supply within days.
FREE_HOLDER_MIN_GAIN = (0.3, 1.0)
FREE_HOLDER_TRIGGER_R5 = (0.12, 0.25)
FREE_HOLDER_DAILY_FRAC = 0.02

# ---------------------------------------------------------------------------
# (e) Main-force presence (主力是否在场) — [HOT-PRESENCE]
# ---------------------------------------------------------------------------
# 游资 concentrate on a small set of names each day (the stocks on the 龙虎榜: limit-ups,
# big movers, news).  ASSUMPTION: a "hot" (题材) stock has hot money on ~60% of days once
# it is in play and is entered on ~25% of days otherwise; an ordinary stock on ~3% of
# days, more after a limit-up, news (attention) or a strong 3-day run.
HOT_STAY_HOT = 0.60
HOT_ENTER_HOT = 0.25
HOT_STAY_COLD = 0.35
HOT_ENTER_COLD = 0.03
