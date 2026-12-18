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
  [ODEAN-1998]    Odean, "Are investors reluctant to realize their losses?",
                  J. Finance 53(5) 1775–1798 — US discount-broker accounts
                  1987–1993 realise gains far more readily than losses
                  (PGR 0.148 vs PLR 0.098).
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
  [SEC-LAW-2019]  《中华人民共和国证券法》（2019 修订）第六十三条：通过证券交易所交易，
                  投资者及一致行动人持有一家上市公司已发行有表决权股份达到 5% 时，事实发生之日
                  起 3 日内报告、通知公司并公告，期间不得再行买卖；达到 5% 后每增减 5%，事实
                  发生之日起至公告后 3 日内不得买卖；每增减 1%，事实发生的次日通知公司并公告；
                  违规超比例买入部分 36 个月内不得行使表决权。第四十四条：持股 5% 以上股东
                  6 个月内买入后卖出或卖出后买入，所得收益归公司所有（短线交易）。
                  第五十四条：禁止利用未公开信息从事相关交易（俗称老鼠仓）。
  [CSRC-OPN-19]   证监会《证券期货法律适用意见第 19 号》2025-01：“每增加或者减少 5%/1%”指
                  持股比例触及 5%、1% 的整数倍（刻度标准）；因股本变化被动触及的不触发。
  [SSE-MKT-MON]   上交所/深交所交易规则 · 异常波动与严重异常波动：主板连续 3 个交易日收盘价
                  涨跌幅偏离值累计 ±20%；科创板/创业板 ±30%；严重异常波动：10 个交易日偏离值
                  累计 +100%/−50%、30 个交易日 +200%/−70%（主板另含 10 个交易日内 3 次同向
                  异常波动）。严重异常波动的公司须披露核查公告，无法披露的停牌核查。
  [LHB-RULES]     交易所公开信息（龙虎榜）：沪深主板 日收盘价涨跌幅偏离值 ±7%、日振幅 15%、
                  日换手率 20% 的各前 5 只（达到涨跌停的按涨跌幅限制比例计算）；创业板（2020 改革后）
                  日收盘价涨跌幅 ±15%、日振幅 30%、日换手率 30% 的各前 5 只；科创板据个例
                  同创业板。公布买入、卖出金额最大的 5 家营业部或交易单元（机构专用席位单列）。
  [BSE-LHB-REAL]  北交所公开交易信息与异常波动标准，取自真实龙虎榜记录的上榜原因（东方财富数据
                  中心 RPT_DAILYBILLBOARD_DETAILSNEW，2025-12-26 至 2026-12 共 236 个交易日、
                  北交所股票 1,600 余条）：当日收盘价涨幅/跌幅达到 ±20% 的前 5 只；当日价格振幅
                  达到 30% 的前 5 只；当日换手率达到 20% 的前 5 只；最近 3 个有成交的交易日收盘价
                  涨跌幅偏离值累计 ±40%（异常波动）；连续 10 个交易日偏离值累计 +150%/−60%、
                  连续 30 个交易日 +300%/−75%、10 个交易日内 3 次同向异常波动（严重异常波动）；
                  退市整理期股票。交易规则原文网页为脚本加载，未能直接读取。
  [BSE-MM-2023]   《北京证券交易所股票做市交易业务细则》（北证公告〔2023〕64号）：连续竞价时段
                  买卖价差不超过 2% 或两个最小价格变动单位（取大），集合竞价时段 3%（取大）；
                  买卖双向各自累计申报数量不低于 1000 股（第十九条）。有效报价时间/参与率的具体
                  比例原文未读到（ASSUMPTION：按科创板 60% 处理）。
  [ACQ-13-2020]   《上市公司收购管理办法》（2020 修订）第十三条：拥有权益的股份达到 5% 后，每增加
                  或者减少 1%，应当在该事实发生的次日通知该上市公司，并予公告（与证券法第六十三条
                  第三款一致）；“1%”按整数刻度理解见 [CSRC-OPN-19]。
  [MARGIN-2026]   沪深北交易所融资融券交易实施细则：单只标的融资余额达到其上市可流通市值
                  25% 时，交易所可于次一交易日暂停其融资买入，降至 20% 以下可恢复（融券余量
                  同理）。融资保证金最低比例：2026-01-19 起新开合约 100%，2026-11-30 起调回
                  80%（三家交易所通知）。维持担保比例最低标准自 2019 年起由券商与客户约定，
                  常见 130%。
  [STAR-MM-2022]  上交所《证券交易业务指南第 8 号——科创板股票做市》（2022-07，官网现行列示）
                  表 1：高/中/低三类股票最大买卖价差 1.5%/2%/3%，最小报价金额 10 万元，连续竞价
                  参与率 60%，开盘/收盘集合竞价参与率各 80%；持续报价参与率 = 5%·开盘 + 5%·收盘
                  + 90%·连续竞价；按秒采样，买卖单均 ≥10 万元且价差不超上限才算有效双边报价；
                  涨跌停时可只单边报价。月度评价：价差率 ≤60% 优秀、≤80% 良好、≤100% 合格；
                  参与率（高类）≥85% 优秀、≥80% 良好、≥70% 合格；评级 A/B/C/D（表 3）。
  [FUND-OPS-2014] 《公开募集证券投资基金运作管理办法》（证监会令第 104 号）第三十条：80% 以上
                  基金资产投资于股票的为股票基金；第三十二条：单只基金持有一家公司证券市值
                  不得超过基金资产净值 10%，同一基金管理人全部基金持有一家公司证券不得超过
                  该证券 10%（双十）；第二十八条：开放式基金应保持不低于基金资产净值 5% 的
                  现金或到期日一年以内的政府债券。
  [FUND-LIQ-2017] 《公开募集开放式证券投资基金流动性风险管理规定》第十五条：同一管理人全部
                  开放式基金持有一家上市公司流通股不得超过其流通股本 15%，全部投资组合 30%。
  [JIANCHI-2024B] 《上市公司股东减持股份管理暂行办法》第二条：大股东减持通过集中竞价买入的
                  股份，只适用第四至八条、第十八条、第二十八至三十条（不需减持预披露）。
  [US-LULD]       LULD 计划（2019 年第 18 次修订，2020 起）：Tier 1（标普 500、罗素 1000 及部分
                  ETP）参考价 >$3 时价格带 5%，Tier 2 为 10%；$0.75–$3 为 20%；开盘 9:30–9:45 不再
                  加倍；收盘 15:35–16:00 仅 Tier 1 与参考价 ≤$3 的 Tier 2 加倍。全市场熔断：标普
                  500 较前收跌 7%/13%（15:25 前）暂停 15 分钟，跌 20% 全天休市。
  [US-PDT-2026]   SEC 2026-04 批准 FINRA 修订 Rule 4210：取消“模式日内交易者”认定与 2.5 万美元
                  最低权益要求，改为日内保证金标准，2026-06-04 生效（过渡期至 2027-10-20）。
  [HOT-PRESENCE]  游资集中在每日少数个股（龙虎榜：涨停、大涨、消息股），多数股票多数
                  交易日没有游资；进出概率为 ASSUMPTION（见 (e) 节）。
  [TICK-CACHE]    data/market_cache/vol_profile_*.json：42 只股票的腾讯实盘分笔样本（每分钟成交
                  快照数、单笔手数分布、五档金额、价差）；Level-1 行情为 3 秒快照，最活跃的股票
                  每分钟约 20 笔。tools/calib_flow.py 按同一网格对照。
  [CO-LAW-2023]   《中华人民共和国公司法》（2023 年 12 月 29 日修订，2024-07-01 施行）第一百一十三条：
                  单独或合计持股 10% 以上的股东请求时，两个月内召开临时股东会；第一百一十四条：
                  董事会、监事会收到请求之日起 10 日内决定并书面答复，都不召集的，连续 90 日以上
                  持股 10% 以上的股东可自行召集和主持；第一百一十五条：股东会 20 日前、临时股东会
                  15 日前通知，持股 1% 以上的股东可在会议召开 10 日前提出临时提案；第一百一十六条：
                  决议经出席股东所持表决权过半数通过，修改章程、增减资本、合并分立解散等三分之二
                  以上；第一百一十七条：累积投票制定义。（国务院网站全文核对）
  [SEC-LAW-2019B] 《证券法》（2019 修订）第六十三条第四款：违反第一、二款买入的，在买入后的三十六
                  个月内，对超过规定比例部分的股份不得行使表决权；第七十五条：收购人持有的被收购
                  公司股票，在收购行为完成后的十八个月内不得转让；第九十条：董事会、独立董事、持
                  有 1% 以上有表决权股份的股东、投资者保护机构可以公开征集股东权利，禁止有偿征集。
                  （国家税务总局法规库全文核对）
  [ACQ-2006]      《上市公司收购管理办法》第二十四条（达 30% 后继续增持应采取要约方式）、第二十五条
                  （预定收购比例不低于 5%）、第三十五条（要约价不低于提示性公告日前 6 个月内收购人
                  取得该股票的最高价）、第三十七条（期限 30–60 日）、第八十四条（控制权情形）。
                  按 2006 年文本核对；转让限制按证券法第七十五条的 18 个月。
  [CG-2025]       《上市公司治理准则》（证监会公告〔2025〕18号，2026-01-01 施行）第十七条：单一股东
                  及其一致行动人拥有权益比例 30% 及以上的公司选举两名以上非独立董事，或选举两名
                  以上独立董事的，应当采用累积投票制。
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
# 严重异常波动阈值按板块：(10日上, 10日下, 30日上, 30日下)；北交所 [BSE-LHB-REAL]
SEVERE_BY_BOARD = {"BSE": (1.50, -0.60, 3.00, -0.75)}
SEVERE_3X_BOARDS = ("MAIN", "ST", "BSE")   # 10 个交易日内 3 次同向异常波动也算严重异常波动


def severe_thresholds(board: str) -> tuple[float, float, float, float]:
    return SEVERE_BY_BOARD.get(board, (SEVERE_10D_UP, SEVERE_10D_DN, SEVERE_30D_UP, SEVERE_30D_DN))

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


def _print_rates():
    """Cached quote-feed observations, in published prints per minute."""
    import json
    from pathlib import Path
    from statistics import median

    cache = Path(__file__).resolve().parent.parent / "data" / "market_cache"
    rates = {}
    for path in cache.glob("vol_profile_*.json"):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            rate = float(row["real_trades_per_min"])
            if 0 < rate <= 60:
                rates[row["symbol"]] = rate
        except (OSError, ValueError, KeyError, TypeError):
            continue
    # ASSUMPTION: stocks without a tape sample use the cross-sectional median.
    return rates, median(rates.values()) if rates else 16.68


PRINTS_PER_MIN, DEFAULT_PRINTS_PER_MIN = _print_rates()

# A-share Level-1 quotes are 3-second snapshots: a print is one snapshot with volume, so the cached
# Tencent tick samples top out at ≈20 prints a minute for the busiest stocks [TICK-CACHE].
PRINT_INTERVAL_SEC = 3.0
# ln(prints per minute) = a + b·ln(20-day turnover, CNY) + c·[ST], least squares on the 42 cached samples
# (residual sd 0.28); used for stocks without a sample.  ST names trade far less often at equal turnover.
PRINT_FIT = (-0.784, 0.169, -0.937)
# Activity of the order-book model before per-stock pacing: ln(fills arrival per 3-second window) =
# a + b·ln(turnover), fitted on 19 sampled stocks (residual sd 0.34).  Retail sends ≈75% of the
# aggressive orders in the model, so pacing retail alone moves the total by 0.75·k + 0.25.
SIM_ACTIVITY_FIT = (-7.078, 0.349)
RETAIL_AGGRESSOR_SHARE = 0.75


def target_prints_per_min(sym: str, adv_cny: float, st: bool) -> float:
    """Real prints per minute for `sym`: its cached tick sample, else the turnover/ST fit."""
    import math
    rate = PRINTS_PER_MIN.get(sym)
    if rate is None:
        a, b, c = PRINT_FIT
        rate = math.exp(a + b * math.log(max(1e5, adv_cny)) + (c if st else 0.0))
    return max(0.2, min(60.0 / PRINT_INTERVAL_SEC, rate))


def retail_split(sym: str, adv_cny: float, st: bool) -> float:
    """How many retail orders (each 1/k the usual size, same turnover) the stock needs so that the share
    of 3-second snapshots with a trade matches the real tape.  Clamped to 0.5–4."""
    import math
    f = min(0.97, max(0.01, target_prints_per_min(sym, adv_cny, st) * PRINT_INTERVAL_SEC / 60.0))
    lam_target = -math.log(1.0 - f)
    a, b = SIM_ACTIVITY_FIT
    lam_model = math.exp(a + b * math.log(max(1e5, adv_cny)))
    share = RETAIL_AGGRESSOR_SHARE
    return max(0.5, min(4.0, (lam_target / lam_model - (1.0 - share)) / share))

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
# 大小盘风格因子：真实近 250 个交易日上证指数与全市场等权日收益的相关系数 0.83、等权对上证的回归
# 斜率 1.43（tools/calib_breadth.py）；没有风格因子时模拟为 0.92 / 1.69。按方差分解，上证指数
# 需要约 0.38%/日 的独立于市场因子的风格波动，才能把相关系数降到 0.83。
STYLE_INDEX_SD = 0.0038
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


# ---------------------------------------------------------------------------
# (a2) Disclosure, short-swing, 龙虎榜, margin monitoring — Step-2 rule set
# ---------------------------------------------------------------------------
STAKE_BAN_STEP = 0.05          # 5% 及其整数倍：报告+公告，期间不得买卖 — [SEC-LAW-2019] 第六十三条
STAKE_NOTICE_STEP = 0.01       # 5% 以上每触及 1% 整数倍：次日通知并公告 — 同上、[CSRC-OPN-19]
STAKE_FIRST_BAN_DAYS = 3       # 首次达到 5%：事实发生之日起 3 日内不得买卖（含当日，按交易日计）
STAKE_STEP_BAN_DAYS = 3        # 之后每增减 5%：至公告后 3 日内不得买卖（模拟于当日收盘后公告）
SHORT_SWING_DAYS = 183         # 6 个月（日历日）— [SEC-LAW-2019] 第四十四条
LHB_RULES = {                  # (收盘涨跌幅或偏离值阈值, 用偏离值?, 振幅, 换手率) — [LHB-RULES]
    "MAIN": (0.07, True, 0.15, 0.20),
    "ST": (0.07, True, 0.15, 0.20),
    "CHINEXT": (0.15, False, 0.30, 0.30),
    "STAR": (0.15, False, 0.30, 0.30),
    "BSE": (0.20, False, 0.30, 0.20),   # 收盘涨跌幅 ±20%、振幅 30%、换手率 20% — [BSE-LHB-REAL]
}
LHB_TOP_N = 5
SEVERE_3X_IN_10D = 3           # 主板：10 个交易日内 3 次同向异常波动 — [SSE-MKT-MON]
MARGIN_SUSPEND_RATIO = 0.25    # 融资余额/流通市值 ≥25% 次日暂停融资买入 — [MARGIN-2026]
MARGIN_RESUME_RATIO = 0.20
MARGIN_BASE_RATIO = 0.03       # ASSUMPTION：全市场融资余额约占流通市值 2–3%（无逐股实时数据时的基线）
MARGIN_INIT_RATIO = 0.80       # 融资保证金最低比例（2026-11-30 起）— [MARGIN-2026]
MARGIN_MAINT_RATIO = 1.30      # 维持担保比例常见约定（券商自定）— [MARGIN-2026]
SEVERE_SUSPEND_PROB = 0.35     # ASSUMPTION：严重异常波动后公司无法当日披露核查公告而停牌核查的概率
INQUIRY_PROB = 0.45            # ASSUMPTION：严重异常波动/连板后交易所发关注函的概率
WATCH_THRESHOLD_MULT = 0.80    # ASSUMPTION：重点监控股票上账户异常交易阈值收紧至 80%（细则第十八条“接近指标”）
