# 研究、盲练与提醒接口

本分支使用现有的 `/api/x/{method}` 和 `simcore.api.call`。研究查询不会报单、改变模拟时钟或把股票升级到完整撮合。研究和训练目前使用沪深京 A 股日线。

## 研究

`GET /api/x/research` 返回策略名称、默认参数、操作列表、行业列表（`industries`）和可选的 A 股基准指数（`benchmarks`）。查询可直接使用下表中的路径，也可将字段放在 JSON 中发给 `POST /api/x/research`，以 `action` 指定同名操作。

| 路径 | 用途 |
| --- | --- |
| `/api/x/screener?board=cyb&min_price=10&sort=turnover&limit=20` | 按实时模拟行情筛选。支持 board、industry、exclude_st、offset、limit、desc。price、pct、turnover、vol_ratio、amplitude、amount、float_cap 和 speed 均可加 min_ 或 max_ 限定上下界。 |
| `/api/x/backtest?symbol=sz000001&strategy=MA_CROSS` | 单股日线回测。策略参数字典 params 通过 POST 传入。 |
| `/api/x/portfolio_backtest?symbols=sz000001,sh600519` | 期初等额分配资金。各标的分别成交，停牌期间按最近净值计。 |
| `/api/x/pairs?symbol_a=sz000001&symbol_b=sh600519` | 在共同交易日拟合对数价格，返回回归系数、价差、标准分、收益相关性和可估算的半衰期。 |
| `/api/x/correlation?symbols=sz000001,sh600519` | 对齐收盘价后计算收益相关矩阵，方差为零时返回 null。 |
| `/api/x/rrg?symbols=sz000001,sh600519&benchmark=sh000300&tail_length=6` | 沿用旧版相对强度、动量和轮动象限计算方法。 |

历史查询接受 `as_of` 和 `lookback_days`。多股票查询最多 12 只，支持逗号分隔代码或 JSON 数组。历史数据优先读取完整撮合中的日线，其他股票使用本地缓存或已构建的行情分片。缺少已完成日线时会返回明确错误。复盘只纳入已结束的交易日，不使用当前盘中的未完成日线。

回测支持 MA_CROSS、MACD_CROSS、KDJ_OVERSOLD、BOLL_MEANREV、RSI_MEANREV、VOLUME_BREAKOUT。可指定 initial_cash、position_pct、start、slippage_bps、stop_loss_pct、take_profit_pct、volume_impact_enabled、impact_coeff_bps 和 max_bar_participation_pct。收盘产生信号，下一交易日开盘执行。沿用模拟器的申报单位、涨跌幅和费用规则。开盘封板按保守方式处理，无法成交的入场信号失效，未完成的退出指令延后。冲击和容量使用此前最多 20 个交易日的成交量估算。期末持仓按收盘价计入净值，不强制平仓。结果用于模拟，日线无法重建真实排队、盘中路径或历史上所有规则变化。

## K 线盲练

向 `POST /api/x/trainer` 发送 `{"action":"start","steps":20,"context":40}`。可指定 symbol 和 pattern_focus，形态可选 ANY、GOLDEN_PIT、BREAKOUT_RETEST、TREND_MARKUP、HIGH_DISTRIBUTION。不指定 symbol 时从沪深京全部 A 股里随机抽取（最多尝试 60 只，取第一只历史足够长的）。每根 K 线返回开高低收、成交量（股）和成交额。

使用响应中的 session_id 和 step 提交 buy、sell 或 hold，fraction 表示操作比例。每次推进一个交易日，重复的旧步号会被拒绝。finish 提前结束并揭晓已出现的行情，未展示的后续价格不返回。GET 查询 status 或 history。练习账户与模拟持仓、资金及行情随机数互相隔离。

## 模拟器内行情提醒

向 `POST /api/x/alerts` 发送 `{"action":"create","symbol":"sz000001","metric":"PRICE_GTE","threshold":12,"one_shot":true}`。支持价格、涨跌幅、五档失衡和封板，完整指标名见 `GET /api/x/alerts`。五档提醒要求该股已经处于完整撮合。重复提醒只有在离开条件区间后重新满足条件且经过 cooldown_sec 才会再次触发。支持 rearm、delete 和 clear_triggered，触发记录通过 `GET /api/x/alerts?action=history` 读取。列表和触发记录带股票名称，列表另带该条件当前的观测值（`current`，暂不可得时为 null）。不发送外部消息。

训练和提醒随身份存档。写操作只接受 POST，传入 role 时校验当前身份。

## 行情日期核查

用 `python tools/audit_snapshot.py --root data/universe` 检查本地日线。用 `python tools/audit_snapshot.py --pages-ref <已抓取的完整提交号>` 检查发布快照。报告区分标注日期、指数日期、个股末根日线覆盖最多的日期，并列出缺失、超前和滞后的股票。加 `--strict` 可在日期不一致、股票缺失或日线超前时返回非零退出码。
