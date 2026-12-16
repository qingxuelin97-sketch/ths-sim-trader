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
