from __future__ import annotations

from typing import Any

from backend.engine.manager import MarketManager
from backend.engine.rules import normalize_symbol
from backend.models import (
    CreateConditionalOrderRequest,
    CreateTwapRequest,
    OrderType,
    PlaceOrderRequest,
    Side,
    SimControlRequest,
)


def get_llm_tool_schemas() -> list[dict[str, Any]]:
    """
    OpenAI / Gemini / Anthropic-compatible Function Calling tool definitions
    for connecting any LLM or Agent directly to the A-Share LOB trading simulator.
    """
    return [
        {
            "type": "function",
            "function": {
                "name": "get_market_observation",
                "description": (
                    "获取指定A股标的的完整实时盘口深度（十档买卖挂单量）、最新价、涨跌停价、委比、"
                    "近期逐笔成交、当前账户可用资金、T+1可卖持仓及当前挂单排队前方手数。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {
                            "type": "string",
                            "description": "A股代码，如 sh600519、sz300750 或 600519",
                        }
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_company_financials",
                "description": (
                    "获取指定A股上市公司的真实 F10 企业财务数据：近多期季报/年报营收、归母净利润、扣非净利润与同比增速、"
                    "毛利率、净利率、ROE、资产负债率、EPS/BPS、资产负债表与经营/投资/筹资现金流、主营产品构成及实时 PE/PB/市值。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {
                            "type": "string",
                            "description": "A股代码，如 sh600519、sz300750 或 600519",
                        }
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "preview_order_liquidity",
                "description": (
                    "下单前预检盘口流动性与滑点：精确计算当前对手盘挂单量是否足够成交、"
                    "预计扫穿几档、预计成交均价与滑点、以及未能即时成交而需排队或撤单的股数。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "A股代码"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "order_type": {
                            "type": "string",
                            "enum": ["LIMIT", "BEST_5_IOC", "BEST_5_LIMIT", "MARKET_IOC", "LIMIT_IOC", "LIMIT_FOK"],
                            "default": "LIMIT",
                        },
                        "price": {"type": "number", "description": "限价单价格（元），市价单可省略"},
                        "quantity": {"type": "integer", "description": "委托股数，买入须为100的整数倍"},
                    },
                    "required": ["symbol", "side", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "place_order",
                "description": (
                    "向拟真撮合引擎提交买卖委托。严格受盘口买量/卖量限制与A股T+1/涨跌停规则约束："
                    "卖量不足买不进足额，买量不足卖不出足额。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "A股代码，如 sh600519"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "order_type": {
                            "type": "string",
                            "enum": ["LIMIT", "ICEBERG", "BEST_5_IOC", "BEST_5_LIMIT", "MARKET_IOC", "LIMIT_IOC", "LIMIT_FOK"],
                            "default": "LIMIT",
                        },
                        "price": {"type": "number", "description": "委托价格（元，精确到0.01，受2%价格笼子与涨跌停限制）"},
                        "quantity": {"type": "integer", "description": "委托股数（主板/创业板100整数倍，科创板>=200股可1股递增）"},
                        "display_quantity": {"type": "integer", "description": "仅ICEBERG冰山单可选：明盘显露股数"},
                        "reason": {"type": "string", "description": "模型交易决策理由（将显示在终端模型监控流）"},
                    },
                    "required": ["symbol", "side", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "cancel_order",
                "description": "撤销一笔尚未完全成交的排队挂单，释放冻结资金或股票。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {"type": "string", "description": "要撤销的委托单ID"},
                    },
                    "required": ["order_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_conditional_order",
                "description": "创建服务端价格条件单（止盈/止损/突破触发），触发后自动走真实有限流动性撮合执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "trigger_op": {"type": "string", "enum": ["GTE", "LTE"]},
                        "trigger_price": {"type": "number"},
                        "quantity": {"type": "integer"},
                        "order_type": {"type": "string", "enum": ["BEST_5_IOC", "LIMIT", "MARKET_IOC"], "default": "BEST_5_IOC"},
                        "limit_price": {"type": "number"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "side", "trigger_op", "trigger_price", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_twap_order",
                "description": "创建机构级 TWAP 智能拆单任务：将大额买卖委托按时间片拆分成多笔子单分批吃单，降低盘口滑点与冲击成本。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "total_quantity": {"type": "integer"},
                        "slices": {"type": "integer", "default": 5},
                        "interval_sec": {"type": "number", "default": 3.0},
                        "order_type": {"type": "string", "enum": ["BEST_5_IOC", "LIMIT", "MARKET_IOC"], "default": "BEST_5_IOC"},
                        "limit_price": {"type": "number"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "side", "total_quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_breadth",
                "description": "获取全市场 A 股实时涨停池（含连板高度、首封时间、板块）与跌停池数量，用于判断市场短线赚钱效应与情绪周期。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "minimum": 4, "maximum": 30, "default": 12},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_capital_flow",
                "description": "获取个股真实主力资金流向（超大单、大单、中单、小单净流入额与占比，以及近 5~10 日主力净流向趋势）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                        "days": {"type": "integer", "minimum": 3, "maximum": 20, "default": 10},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_strategy_backtest",
                "description": "在指定股票的真实历史 K 线上运行量化策略回测（支持 MA_CROSS / MACD_CROSS / KDJ_OVERSOLD / BOLL_MEANREV / RSI_MEANREV / VOLUME_BREAKOUT 及止盈止损参数），严格计提 A 股 T+1、佣金印花税与滑点，返回收益/夏普/索提诺/卡玛/最大回撤与交易明细。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                        "strategy": {
                            "type": "string",
                            "enum": ["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"],
                            "default": "MA_CROSS",
                        },
                        "period": {"type": "string", "enum": ["1d", "60m", "30m"], "default": "1d"},
                        "slippage_bps": {"type": "number", "default": 5.0},
                        "stop_loss_pct": {"type": "number", "description": "可选硬止损%"},
                        "take_profit_pct": {"type": "number", "description": "可选目标止盈%"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "optimize_backtest_strategy",
                "description": "在历史 K 线上执行参数网格寻优（最多64组超参），自动按夏普/索提诺/卡玛/总收益筛选最优策略参数。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "strategy": {
                            "type": "string",
                            "enum": ["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"],
                            "default": "MA_CROSS",
                        },
                        "period": {"type": "string", "enum": ["1d", "60m", "30m"], "default": "1d"},
                        "metric": {"type": "string", "enum": ["sharpe_ratio", "total_return_pct", "calmar_ratio", "sortino_ratio", "alpha_pct"], "default": "sharpe_ratio"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_portfolio_backtest",
                "description": "多标的 A 股组合历史回测：按共同交易日对齐并计算组合总净值、风险指标及标的两两收益相关性矩阵。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                        "strategy": {
                            "type": "string",
                            "enum": ["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"],
                            "default": "MA_CROSS",
                        },
                        "period": {"type": "string", "enum": ["1d", "60m", "30m"], "default": "1d"},
                    },
                    "required": ["symbols"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_margin_and_lhb",
                "description": "获取个股真实两融余额（融资余额/融资净买入/融券余量）及近期龙虎榜上榜与前五买卖营业部/机构席位。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "股票代码，例如 sh600519 或 sz300059"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_pov_order",
                "description": "创建机构级 POV（Percentage of Volume）跟量算法单：按市场实时新增成交量的固定占比自动分批拆单吃单，最大限度隐藏大单意图并降低冲击成本。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "total_quantity": {"type": "integer", "description": "总目标股数（100整倍数）"},
                        "participation_rate_pct": {"type": "number", "default": 15.0, "description": "市场成交量占比%，范围 2~50"},
                        "max_slice_lots": {"type": "integer", "default": 50, "description": "单笔子单最大手数上限"},
                        "order_type": {"type": "string", "enum": ["BEST_5_IOC", "LIMIT", "MARKET_IOC"], "default": "BEST_5_IOC"},
                        "limit_price": {"type": "number"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "side", "total_quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_microstructure_analytics",
                "description": "获取个股订单簿微观结构深度指标：L1/L5/L10 失衡度 OBI、成交量加权微价 Microprice、VPIN 毒性指标、Kyle's Lambda 1% 冲击容量及 10万~1000万 扫盘滑点冲击曲线。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "股票代码，例如 sh600519 或 sz300027"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_account_tca",
                "description": "获取账户交易成本分析报告（TCA）：执行落差（Implementation Shortfall bps）、挂单/吃单占比、价格改善笔数、分标的与分算法滑点及费率归因。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_trailing_stop_order",
                "description": "创建移动追踪止损/止盈单（SELL 自动追踪最高价并在回撤指定百分比后市价平仓；支持可选激活价）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["SELL", "BUY"], "default": "SELL"},
                        "quantity": {"type": "integer"},
                        "trail_pct": {"type": "number", "default": 2.0, "description": "从最高/最低点回撤或反弹触发的百分比"},
                        "activation_price": {"type": "number", "description": "可选激活价"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_vwap_order",
                "description": "创建机构级 VWAP 成交量剖面拆单（按 A 股 U 型/前重/后重权重动态分配各片股数以贴合日内成交量分布）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "total_quantity": {"type": "integer"},
                        "slices": {"type": "integer", "default": 6},
                        "interval_sec": {"type": "number", "default": 3.0},
                        "profile": {"type": "string", "enum": ["ASHARE_U", "FRONT_LOADED", "BACK_LOADED"], "default": "ASHARE_U"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "side", "total_quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_margin_account",
                "description": "获取账户融资融券状态：总资产、融资负债本息、净资产、维持担保比例（140%预警/130%强平）与剩余可融资买入额度。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "repay_margin_debt",
                "description": "使用可用现金偿还融资融券负债（先还累计利息再还本金）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "amount": {"type": "number", "description": "还款金额（元）"},
                    },
                    "required": ["amount"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sector_flows",
                "description": "获取 A 股实时行业板块或概念板块主力资金净流入与净流出排行（含领涨龙头代码与涨幅），用于捕捉主线板块轮动。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "board_type": {"type": "string", "enum": ["INDUSTRY", "CONCEPT"], "default": "INDUSTRY"},
                        "limit": {"type": "integer", "minimum": 5, "maximum": 50, "default": 12},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "screen_market",
                "description": "多因子实时条件选股器：按涨跌幅、盘口 OBI 买压失衡度、VPIN、1%冲击容量、市盈率、市值、流动性档位等筛选标的并排序。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "min_change_pct": {"type": "number"},
                        "max_change_pct": {"type": "number"},
                        "min_obi_l5": {"type": "number"},
                        "max_pe_ttm": {"type": "number"},
                        "cap_tiers": {"type": "array", "items": {"type": "string"}},
                        "sectors": {"type": "array", "items": {"type": "string"}},
                        "sort_by": {
                            "type": "string",
                            "enum": ["change_pct", "obi_l5", "turnover_rate", "turnover_amount", "market_cap_yi", "pe_ttm", "volume_ratio", "vpin_score", "band_1pct_rmb"],
                            "default": "obi_l5",
                        },
                        "limit": {"type": "integer", "default": 15},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "place_basket_order",
                "description": "一篮子多标的组合下单：可按精确股数或目标资金金额 (target_notional_rmb) 自动向下取整 A 股整手并一次性执行或 dry_run 预演。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "legs": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "symbol": {"type": "string"},
                                    "side": {"type": "string", "enum": ["BUY", "SELL"]},
                                    "quantity": {"type": "integer"},
                                    "target_notional_rmb": {"type": "number"},
                                    "order_type": {"type": "string", "default": "BEST_5_IOC"},
                                    "price": {"type": "number"},
                                    "use_margin": {"type": "boolean", "default": False},
                                },
                                "required": ["symbol", "side"],
                            },
                        },
                        "dry_run": {"type": "boolean", "default": False},
                        "atomic_precheck": {"type": "boolean", "default": False},
                        "reason": {"type": "string"},
                    },
                    "required": ["legs"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_abnormal_monitor",
                "description": "查询个股 A 股交易所异动与严重异动监管指标（3日累计偏离±20%/±30%/±12%红线、10日+100%/30日+200%严重异动监管偏离及次日触发异动/停牌参考价）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519 或 sz300059"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_quant_factors",
                "description": "获取个股 18+ 项实时+历史多维量化因子（动量、MA多空排列、RSI14、KDJ、布林Z-Score、ATR、年化波动、Amihud非流动性、量比、盘口OBI/Microprice/VPIN与综合Alpha评分）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_portfolio_stress_test",
                "description": "对当前账户持仓运行机构级风控压力测试：输出对沪深300 Beta、1日 VaR(95%/99%) 与 CVaR、集中度HHI、真实L2盘口瞬间清仓滑点及股灾冲击下的维持担保比例预警。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "shock_pcts": {"type": "array", "items": {"type": "number"}, "description": "可选大盘冲击%列表，如 [-3, -5, -10]"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_sniper_order",
                "description": "创建机构级隐身流动性狙击单 (SNIPER)：完全不留明盘挂单避免被量化抢跑，仅当对手盘达标价位出现流动性时以 LIMIT_IOC 瞬时吃单。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"]},
                        "total_quantity": {"type": "integer"},
                        "limit_price": {"type": "number"},
                        "max_slice_lots": {"type": "integer", "default": 30},
                        "min_sweep_lots": {"type": "integer", "default": 1},
                        "timeout_sec": {"type": "number", "default": 300.0},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "side", "total_quantity", "limit_price"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_trading_journal",
                "description": "获取账户 FIFO 闭环交易复盘日志：包含逐笔买卖回合盈亏、胜率、盈亏比、盈亏因子、期望值、最大连胜连亏与分标的收益归因。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "analyze_pairs_spread",
                "description": "对两只 A 股执行统计套利配对价差分析：计算 OLS 对冲比 β、相关性 R²、Ornstein-Uhlenbeck 均值回归半衰期与实时 Z-Score 配对交易信号。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol_a": {"type": "string", "description": "标的 A，如 sh600519"},
                        "symbol_b": {"type": "string", "description": "标的 B，如 sh600036"},
                        "lookback_days": {"type": "integer", "default": 60},
                        "entry_z": {"type": "number", "default": 2.0},
                    },
                    "required": ["symbol_a", "symbol_b"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_sub_accounts",
                "description": "列出所有多账户独立子组合及其实时净值、收益率与持仓数（支持排行榜排序）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sort_by_pnl": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_correlation_matrix",
                "description": "计算多只 A 股的截面相关性矩阵、年化波动率、沪深300 Beta、夏普率及最相关/最分散配对。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}, "description": "标的列表，留空默认自选池前8只"},
                        "lookback_days": {"type": "integer", "default": 60},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "rebalance_portfolio",
                "description": "机构级目标权重组合一键再平衡：支持 EQUAL_WEIGHT / INVERSE_VOL（波动率倒数风险平价）/ ALPHA_SCORE / CUSTOM 权重，自动按先卖后买顺序、A股整手与 T+1 约束预演或执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "weighting_mode": {"type": "string", "enum": ["CUSTOM", "EQUAL_WEIGHT", "INVERSE_VOL", "ALPHA_SCORE"], "default": "INVERSE_VOL"},
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "target_weights": {"type": "object", "additionalProperties": {"type": "number"}},
                        "cash_reserve_pct": {"type": "number", "default": 5.0},
                        "liquidate_unlisted": {"type": "boolean", "default": False},
                        "dry_run": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_chip_profile",
                "description": "获取 A 股经典移动筹码分布（CYQ）：基于历史真实换手率衰减计算获利盘占比、套牢盘占比、全市场平均成本、主筹码峰、90%/70% 筹码集中度及下方支撑/上方抛压位。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                        "bins": {"type": "integer", "default": 40, "minimum": 16, "maximum": 80},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_alert_rule",
                "description": "创建服务端实时行情/盘口微结构预警规则（支持价格突破/跌破、涨跌幅、OBI失衡、VPIN毒性流、涨跌停封板），命中时自动记录审计日志并推送 HMAC Webhook。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "metric": {
                            "type": "string",
                            "enum": [
                                "PRICE_GTE",
                                "PRICE_LTE",
                                "CHANGE_PCT_GTE",
                                "CHANGE_PCT_LTE",
                                "OBI_L5_GTE",
                                "OBI_L5_LTE",
                                "VPIN_GTE",
                                "LIMIT_UP_SEAL",
                                "LIMIT_DOWN_SEAL",
                            ],
                        },
                        "threshold": {"type": "number"},
                        "one_shot": {"type": "boolean", "default": True},
                        "cooldown_sec": {"type": "number", "default": 60.0},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "metric", "threshold"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_walk_forward_backtest",
                "description": "运行机构级 Walk-Forward 滚动样本外检验：每折样本内参数网格寻优后在严格样本外窗口评估，输出复利 OOS 收益、WFE 效率和过拟合风险评级。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "strategy": {"type": "string", "enum": ["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"], "default": "MA_CROSS"},
                        "folds": {"type": "integer", "default": 3, "minimum": 2, "maximum": 6},
                        "metric": {"type": "string", "enum": ["sharpe_ratio", "sortino_ratio", "calmar_ratio", "total_return_pct", "alpha_pct"], "default": "sharpe_ratio"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_monte_carlo_backtest",
                "description": "运行蒙特卡洛 Bootstrap 交易序列重抽样风控模拟：输出 P5/P50/P95 净值置信扇形带、P95 极端最大回撤、盈利概率与回撤破产概率。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "strategy": {"type": "string", "enum": ["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV", "RSI_MEANREV", "VOLUME_BREAKOUT"], "default": "MA_CROSS"},
                        "simulations": {"type": "integer", "default": 500, "minimum": 50, "maximum": 3000},
                        "ruin_threshold_pct": {"type": "number", "default": 20.0},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_compliance_report",
                "description": "获取账户机构级税费对账与程序化合规报告（精确核对佣金/印花税/过户费/红利税/两融利息，统计撤单率、报撤比、自成交防范 STP 次数与合规评级）。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_corporate_calendar",
                "description": "获取 A 股上市公司财报预约/实际披露日历及股权登记日、除权除息日等公司行动大事记。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_grid_strategy",
                "description": "创建 A 股自动化量化网格交易策略（设定价格上下沿、网格格数与每格股数，下跌跨格自动低吸，上涨跨格且 T+1 解锁时自动高抛）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "lower_price": {"type": "number"},
                        "upper_price": {"type": "number"},
                        "grid_levels": {"type": "integer", "default": 6, "minimum": 3, "maximum": 30},
                        "shares_per_grid": {"type": "integer", "default": 200},
                        "max_total_trades": {"type": "integer", "default": 20},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "lower_price", "upper_price"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_pairs_trigger",
                "description": "创建统计套利配对价差自动触发任务：监控两只 A 股比价 price_a/price_b，触达阈值时自动按先卖后买顺序执行双腿委托。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol_a": {"type": "string"},
                        "symbol_b": {"type": "string"},
                        "trigger_ratio_op": {"type": "string", "enum": ["LTE", "GTE"]},
                        "trigger_ratio": {"type": "number"},
                        "action_on_trigger": {"type": "string", "enum": ["BUY_A_SELL_B", "SELL_A_BUY_B", "BUY_A_ONLY", "BUY_B_ONLY"], "default": "BUY_A_SELL_B"},
                        "qty_a": {"type": "integer", "default": 0},
                        "qty_b": {"type": "integer", "default": 0},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol_a", "symbol_b", "trigger_ratio_op", "trigger_ratio"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_orderflow_footprint",
                "description": "获取机构级日内订单流足迹图与量价分布（主控成交峰 POC、70% 价值区 VAH/VAL、分价位主动买卖失衡与 CVD 累计量价背离监测）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                        "limit": {"type": "integer", "default": 200},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_mtf_confluence",
                "description": "运行 5分/15分/60分/日K 四周期技术共振扫描器，输出各周期趋势、RSI/MACD 与加权综合多空共振评分。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sh600519"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "simulate_execution_schedule",
                "description": "运行机构级 Almgren-Chriss 事前最优拆单模拟器：针对计划下单股数与紧迫度，对比瞬时扫盘/TWAP/A股U型VWAP/POV/Almgren-Chriss五种算法的预期执行落差(bps)、时机波动风险并推荐最优拆单轨迹。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"], "default": "BUY"},
                        "quantity": {"type": "integer"},
                        "horizon_minutes": {"type": "number", "default": 30.0},
                        "slices": {"type": "integer", "default": 10},
                        "urgency": {"type": "string", "enum": ["PASSIVE", "BALANCED", "URGENT"], "default": "BALANCED"},
                    },
                    "required": ["symbol", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "optimize_portfolio_weights",
                "description": "运行机构级 Markowitz 均值方差 / Ledoit-Wolf 收缩协方差 / 风险平价 (ERC) / 最大分散化组合权重优化，输出单票风险贡献、有效前沿曲线与可直接传入 rebalance_portfolio 的目标权重字典。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "objective": {"type": "string", "enum": ["MAX_SHARPE", "MIN_VOLATILITY", "RISK_PARITY", "MAX_DIVERSIFICATION"], "default": "RISK_PARITY"},
                        "lookback_days": {"type": "integer", "default": 90},
                        "max_weight_pct": {"type": "number", "default": 50.0},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_rrg_rotation",
                "description": "计算 RRG 相对轮动图（JdK RS-Ratio 与 RS-Momentum 四象限：领涨/转弱/滞后/改善潜伏及最近 N 期顺时针轮动尾迹），用于捕捉板块与龙头风格轮动。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "benchmark": {"type": "string", "default": "sh000300"},
                        "tail_length": {"type": "integer", "default": 6},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_alpha_leaderboard",
                "description": "对股票池运行六大因子（动量/趋势/均值回归/低波/微观订单流/流动性）横截面 Z-Score 综合 Alpha 排名，返回分位数评级与 Top-K 调仓权重。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "preset": {"type": "string", "enum": ["BALANCED_ALPHA", "MOMENTUM_LEADER", "LOW_VOL_DEFENSIVE", "MICROSTRUCTURE_FLOW"], "default": "BALANCED_ALPHA"},
                        "top_k": {"type": "integer", "default": 3},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "short_sell_margin",
                "description": "执行真实 A 股融券卖出做空（需先开启两融账户；严格校验提价规则与维持担保比例，卖出所得资金锁定为融券专用冻结金）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "quantity": {"type": "integer"},
                        "price": {"type": "number", "description": "可选限价（须 >= 最新成交价）"},
                        "reason": {"type": "string"},
                    },
                    "required": ["symbol", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "buy_to_cover_margin",
                "description": "执行真实 A 股买券还券平空仓（从卖盘买入还券，自动释放融券冻结资金并结算空头净盈亏）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "quantity": {"type": "integer"},
                        "price": {"type": "number"},
                        "reason": {"type": "string"},
                    },
                    "required": ["symbol", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_short_positions",
                "description": "查询当前账户全部融券空头负债持仓、融券冻结资金与实时空头浮盈亏。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_stock_volume_profile",
                "description": "获取单只 A 股专属实盘交易量画像（腾讯真实逐笔频次与手数分位数 p25/p50/p75/p90、5日/20日真实日均成交额、散户/大单占比与同花顺人气排名）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sz300027 或 sh600519"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_attention",
                "description": "获取个股实时市场曝光度与散户入场率状态（中小盘拉升后触发短线精灵/登涨幅榜/冲人气热榜引发的散户入场倍率、FOMO/恐慌情绪与新增承接系数）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_ths_hot_rank",
                "description": "获取同花顺实时全市场人气热榜 Top 50（真实热度、连板标签、涨跌幅与概念题材）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "default": 30, "minimum": 5, "maximum": 100},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sector_contagion",
                "description": "获取实时板块/概念龙头共振与溢出雷达（龙头封板或急拉带动同板块/同概念小盘股被看见补涨，以及高位龙头炸板大面对同板块的拖累）。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sim_lhb",
                "description": "获取个股今日实时仿真龙虎榜买卖前五席位（查看我方下单排在买几/卖几，以及游资、机构、拉萨散户各自净买卖额与交易所龙虎榜上榜判定）。",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "标的代码"}},
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_regime",
                "description": "识别个股量化市场状态（Hurst 指数、Wilder ADX/+DI/-DI、Kaufman 效率比、波动率挤压与推荐策略匹配）。",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "标的代码"}},
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_chart_patterns",
                "description": "扫描个股经典 A 股 K 线与量价形态（阳包阴、金针探底、避雷针、启明星/黄昏星、天量滞涨、20日突破、W双底/M双头）。",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "标的代码"}},
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_shortline_radar",
                "description": "获取同花顺级全市场实时短线精灵异动流（火箭发射、高台跳水、大笔扫货/砸盘、封板/炸板/二次回封、登榜被看见、板块龙头共振）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "可选按标的过滤"},
                        "event_type": {"type": "string", "description": "可选按异动类型过滤"},
                        "limit": {"type": "integer", "default": 30},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_emotion_cycle",
                "description": "获取 A 股短线情绪周期温度计（冰点/修复/发酵/高潮/退潮分歧五阶段判定、封板成功率与建议仓位上限）。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_portfolio_attribution",
                "description": "获取机构级组合敞口与流动性归因诊断（行业/市值分层/板块敞口、多空净暴露、10%ADV加权变现天数、T+1锁仓比与筹码/炸板风控告警）。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "hydrate_hot_stocks",
                "description": "从同花顺实时人气热榜自动筛选并装载热门中小盘标的的真实逐笔量能 DNA 与概念标签至仿真盘。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 15},
                        "cap_tiers": {"type": "array", "items": {"type": "string"}, "default": ["MICRO", "SMALL", "MID"]},
                        "add_to_watchlist": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_impact_matrix",
                "description": "跨盘股真实量能冲击对比实验室：统一用指定金额（如 100 万）横向对比多只股票的 20日ADV、真实逐笔频次、1%冲击容量与买卖扫盘滑点/砸空状态。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "order_rmb": {"type": "number", "default": 1000000.0},
                        "hydrate_real_volume": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "configure_circuit_breaker",
                "description": "查询、配置或激活/重置账户级风控熔断器与全局紧急停止 Kill-Switch（支持最大回撤、日亏上限、60秒防失控频控及自动撤单停算法）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "enabled": {"type": "boolean"},
                        "max_drawdown_pct": {"type": "number"},
                        "max_daily_loss_pct": {"type": "number"},
                        "max_orders_per_minute": {"type": "integer"},
                        "kill_switch_active": {"type": "boolean"},
                        "reset_trip": {"type": "boolean"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sim_capital_flow",
                "description": "获取仿真盘个股实时日内四层资金流向（超大单/大单/中单/小单净额、主力拉升 vs 借散户接盘派发格局判定与逐分钟净流曲线）。",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "标的代码"}},
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_board_sniper",
                "description": "创建 A 股打板扫板 / 炸板二次回封狙击算法（临近涨停且卖一余量低于阈值时按涨停价瞬间扫板点火，遇大面跳水自动回避）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "mode": {"type": "string", "enum": ["SWEEP_BOARD", "RESEAL_SNIPER"], "default": "SWEEP_BOARD"},
                        "quantity": {"type": "integer", "minimum": 100},
                        "trigger_pct_of_limit": {"type": "number", "default": 98.8},
                        "max_ask_lots_to_fire": {"type": "integer", "default": 800},
                    },
                    "required": ["symbol", "quantity"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_key_levels",
                "description": "获取个股实时关键阻力支撑与分时 VWAP ±1σ/±2σ 偏离带（融合筹码峰、枢轴点、20日高低、盘口大单墙与整数关口，输出短线盈亏比）。",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "标的代码"}},
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inject_sim_catalyst",
                "description": "向仿真盘注入突发利好或利空公告催化剂（业绩预增/政策利好/订单中标/监管问询/股东减持/业绩暴雷）并向同板块传导共振。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "catalyst_type": {
                            "type": "string",
                            "enum": ["EARNINGS_BEAT", "POLICY_TAILWIND", "MAJOR_CONTRACT", "REGULATORY_INQUIRY", "SHAREHOLDER_REDUCE", "EARNINGS_MISS"],
                        },
                        "intensity": {"type": "number", "default": 1.0},
                        "propagate_to_sector": {"type": "boolean", "default": True},
                    },
                    "required": ["symbol", "catalyst_type"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "calibrate_sim_from_live",
                "description": "从正在运行的真实A股实盘实时采集连续竞价五档深度、价差、盘中逐笔成交频率与同花顺热榜，无损抄盘标定更新拟真盘，并返回 SIM vs LIVE 拟合报告。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}, "description": "指定标的代码列表，留空标定全自选池"},
                        "include_hot_top_n": {"type": "integer", "minimum": 0, "maximum": 20, "default": 6},
                        "sync_prices": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_live_calibration_report",
                "description": "查询当前拟真盘与实盘的五档挂单深度、价差与成交频率对比标定报告。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "start_live_market_recording",
                "description": "直录正在运行的真实A股实盘五档盘口与逐笔流为可回放 JSONL 会话（仿真模式下也可后台同步录盘，随后可按帧回放至仿真撮合引擎）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "max_frames": {"type": "integer", "minimum": 10, "maximum": 20000, "default": 600},
                        "note": {"type": "string", "default": ""},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_live_market_wind",
                "description": "查询当前实盘大盘指数、涨跌停宽度、同花顺热点概念与行业板块风口同步状态。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "sync_live_market_wind",
                "description": "立即采集此刻实盘大盘指数、涨跌停情绪与行业资金风口映射到拟真盘板块轮动，并可启停实盘影子公允价值跟踪 (LIVE_SHADOW)。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "mirror_live_wind": {"type": "boolean"},
                        "live_shadow_enabled": {"type": "boolean"},
                        "shadow_strength": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "refresh_now": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_live_orderbook_radar",
                "description": "实时扫描实盘或拟真盘全自选池五档挂单结构，识别主力托单墙、压单墙、涨停封板强度、五档失衡度 OBI 与微价偏移。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "source_mode": {"type": "string", "enum": ["LIVE", "SIM"], "default": "LIVE"},
                        "refresh_live": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_impact_curve",
                "description": "获取个股从 ¥5万 到 ¥1000万 的双向 L2 扫单冲击弹性曲线、Kyle's Lambda（每百万滑点bp）与 50bp 内最大可容纳资金量。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "source_mode": {"type": "string", "enum": ["AUTO", "SIM", "LIVE"], "default": "AUTO"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_streak_ladder",
                "description": "获取实盘 A 股实时连板梯队（首板/2连板/3连板…）、空间总龙头、炸板率/封板率与涨停主线题材生态，并同步反哺拟真盘封板博弈强度。",
                "parameters": {
                    "type": "object",
                    "properties": {"force_refresh": {"type": "boolean", "default": False}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sim_fidelity_history",
                "description": "查询盘中历次实盘标定的拟真盘 vs 实盘五档深度与成交频率拟合度时序走势。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "sync_live_intraday",
                "description": "将今日 09:30 至此刻正在运行的真实 A 股分时走势、均价线与每分钟量能柱无损注入拟真盘空闲标的。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "skip_user_active": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_orb_vwap_scanner",
                "description": "全自选池扫描 15m/30m 开盘区间突破 (ORB) 状态、分时均价线站稳占比与回踩企稳信号，输出日内趋势强弱排序。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "source_mode": {"type": "string", "enum": ["LIVE", "SIM"], "default": "LIVE"},
                        "refresh_live": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "calculate_smart_order_size",
                "description": "流动性感知智能仓位与不打穿盘口测算器：联立风险预算、可用资金/T+1、实时L2滑点上限与五档深度占比，返回建议下单股数与最优执行算法(LIMIT/ICEBERG/TWAP/VWAP)。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "side": {"type": "string", "enum": ["BUY", "SELL"], "default": "BUY"},
                        "risk_budget_pct": {"type": "number", "default": 1.5},
                        "stop_loss_pct": {"type": "number", "default": 3.0},
                        "max_slippage_bps": {"type": "number", "default": 25.0},
                        "max_book_participation_pct": {"type": "number", "default": 35.0},
                        "target_notional_rmb": {"type": "number"},
                        "source_mode": {"type": "string", "enum": ["AUTO", "SIM", "LIVE"], "default": "AUTO"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_execution_quality",
                "description": "获取账户级执行质量评分、加权滑点成本、价格改善节省、Maker被动成交占比，以及按盘股分层和订单类型的执行归因诊断。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_stylized_facts",
                "description": "对比拟真盘与实盘1分钟收益率典型事实（波动率、超额峰度、波动聚集、成交方向持续性、平盘占比与盘口健康度），并可选用今日实盘重标定拟真价格过程。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "refresh_live": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_correlation_fidelity",
                "description": "获取实盘 vs 拟真跨股日内相关性矩阵与多因子 PCA 联动载荷（同板块共振与大盘/风格跷跷板效应），并用今日实盘分钟走势重新拟合拟真联动因子。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "refresh_live": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_intraday_regime_profile",
                "description": "对比实盘与拟真全天6时段量能/波动解耦 U 型曲线及 11:30→13:00 午间休市跳空重定价指标。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "refresh_live": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_exchange_surveillance",
                "description": "获取沪深交易所实时操盘异常交易监管状态（风险分、四级梯度处罚状态、重点监控标的、盘中停权倒计时与最近违规警示函列表）。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_orderbook_fidelity",
                "description": "获取实盘 vs 拟真 L2 五档盘口微结构拟真度报告（买卖价差、五档厚度比、一档占比、挂单坡度、报撤成比 OTR 与 Cont-Kukanov-Stoikov OFI 微价预测相关性）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "refresh_live": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_auction_state",
                "description": "获取标的实时集合竞价微结构状态（09:15-09:20 试盘假封单与 09:19 撤假单监测、09:24/14:59 尾分钟放量系数）以及连续竞价涨跌停磁吸区强度。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码，如 sz002024 或 sh600519"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_realism_scorecard",
                "description": "获取全维度 A 股实盘拟真度五支柱总评分卡（L2五档微结构、1m典型事实、跨股PCA联动、全天6时段U型曲线、交易所制度完备度）与薄弱短板诊断。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "refresh_live": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "heal_sim_realism",
                "description": "触发一键实盘拟真度闭环自愈标定（重对齐五档深度、1m随机波动目标与跨股PCA因子载荷）并返回修复前后总分变化。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_tape_fidelity",
                "description": "获取实盘 vs 拟真逐笔成交微结构拟真度报告（外盘主动买占比、逐笔中位数/90分位手数、大单占比与同向连击持续性）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                        "refresh_live": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_realism_history",
                "description": "获取6支柱拟真度时序评分历史、深度漂移遥测与后台闭环自愈巡检状态（可设 run_watchdog_now=true 立即触发一次巡检自愈）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "run_watchdog_now": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_tactical_scanner",
                "description": "实时扫描全市场26只标的的盘口主力战术（压单吸筹/托单派发/洗盘挖坑/诱多假突破）、CVD量价底顶背离、隐藏冰山/假墙与两融高拥挤度，按异动强度排序。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "返回前N只异动标的，默认20"},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_tactical_orderflow",
                "description": "获取指定标的的盘中主力战术剧本（压单吸筹/托单派发/洗盘挖坑/诱多假突破）、量价CVD背离信号与隐藏冰山/异常压托墙诊断。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "set_kline_campaign_stage",
                "description": "主力周期导演台：将指定标的立即切换至六大多日坐庄阶段之一（BOX_ACCUMULATION/GOLDEN_PIT_SHAKEOUT/BREAKOUT_RETEST/TREND_MARKUP/HIGH_DISTRIBUTION/DOWNTREND_REPAIR）用于K线形态演练。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码"},
                        "stage": {
                            "type": "string",
                            "enum": ["BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT", "BREAKOUT_RETEST", "TREND_MARKUP", "HIGH_DISTRIBUTION", "DOWNTREND_REPAIR"],
                            "description": "目标主力周期阶段",
                        },
                    },
                    "required": ["symbol", "stage"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_kline_campaign",
                "description": "获取指定标的的多日主力画线周期（箱体吸筹/黄金坑洗盘/放量突破回踩/沿5日线主升/高位派发）、MA5/10/20位置、今日画线剧本与日K形态识别。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "simulate_multi_days",
                "description": "对全市场自选池或指定股票连续推演多日交易（1~60天），生成高拟真多日主力画线日K走势与形态工艺评分。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "days": {"type": "integer", "minimum": 1, "maximum": 60, "default": 10},
                        "symbols": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_kline_audit",
                "description": "对全市场股票的多日主力 K 线做盘工艺进行统一审计（阶段分布、阳包阴/护缺口/颈线回踩/W底高阶剧本与平均工艺评分）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbols": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_mainline_rotation",
                "description": "获取当前 A 股多日主线板块轮动状态（领涨主线板块、龙头股、跷跷板对冲板块与历次高低切换历史）。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "sim_step",
                "description": "在仿真模式下手动推进 N 个微观结构撮合步（适合强化学习或同步大模型回测）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "标的代码"},
                        "steps": {"type": "integer", "minimum": 1, "maximum": 100, "default": 5},
                    },
                },
            },
        },
    ]


def build_agent_observation(mgr: MarketManager, symbol: str) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    snap = mgr.get_orderbook(sym)
    acct = mgr.get_account_snapshot()
    pos = next((p for p in acct.positions if p.symbol == sym), None)
    open_orders = mgr.account.get_orders(active_only=True, symbol=sym)
    ticks = mgr.get_ticks(sym, limit=20)
    k5 = mgr.get_klines(sym, "5m")[-15:]

    ask_5_lots = sum(l.lots for l in snap.asks[:5])
    bid_5_lots = sum(l.lots for l in snap.bids[:5])
    summary = (
        f"[{snap.sim_time_str} {snap.session_phase.value} | 盘口态势: {snap.market_regime}] {mgr.metas[sym].name}({sym}) 最新价 ¥{snap.last_price:.2f} ({snap.change_pct:+.2f}%), "
        f"涨停 ¥{snap.limit_up:.2f} / 跌停 ¥{snap.limit_down:.2f}, 2%价格笼子[¥{snap.sell_cage_min:.2f}, ¥{snap.buy_cage_max:.2f}], "
        f"五档总卖量 {ask_5_lots}手(当前价带卖盘余量{snap.ask_supply_pct:.0f}%) / 五档总买量 {bid_5_lots}手(承接{snap.bid_supply_pct:.0f}%), 委比 {snap.weibi_pct:+.1f}%, "
        f"可用资金 ¥{acct.available_cash:,.2f}, 持仓 {pos.total_qty if pos else 0}股（T+1可卖 {pos.available_qty if pos else 0}股）。"
    )
    if not snap.can_cancel_now:
        summary += " 【注意：当前处于集合竞价不可撤单时段！】"
    if snap.ask_exhausted and not snap.is_limit_up:
        summary += " 【警告：卖盘已被买空（流动性真空），当前无卖单可吃，买单只能排队或抬价吸引高位获利盘！】"
    if snap.bid_exhausted and not snap.is_limit_down:
        summary += " 【警告：买盘已被砸空（承接枯竭），当前无买单可砸，卖单只能滞留卖一！】"
    if snap.is_limit_up:
        summary += f" 【警告：当前涨停封死（封单 {snap.seal_lots}手 / ¥{snap.seal_amount_yuan / 1e8:.2f}亿），卖盘为0，买入仅能排队！】"
    if snap.is_limit_down:
        summary += f" 【警告：当前跌停封死（压单 {snap.seal_lots}手 / ¥{snap.seal_amount_yuan / 1e8:.2f}亿），买盘为0，卖出仅能排队！】"
    if snap.last_game_event:
        summary += f" 最新博弈异动：{snap.last_game_event}"
    surv = mgr.get_surveillance_status()
    if surv.risk_score > 0 or surv.enforcement_level != "NORMAL":
        summary += f" 【交易所监管：{surv.enforcement_label}，风险分 {surv.risk_score:.0f}/100】"

    return {
        "summary_text": summary,
        "system": mgr.get_system_status(),
        "surveillance": surv.model_dump(),
        "symbol_meta": mgr.metas[sym].model_dump(),
        "orderbook": snap.model_dump(),
        "liquidity_metrics": {
            "ask_top5_shares": ask_5_lots * 100,
            "bid_top5_shares": bid_5_lots * 100,
            "ask_top10_shares": snap.total_ask_volume,
            "bid_top10_shares": snap.total_bid_volume,
            "spread": snap.spread,
            "spread_bps": snap.spread_bps,
            "weibi_pct": snap.weibi_pct,
        },
        "recent_ticks": [t.model_dump() for t in ticks],
        "recent_klines_5m": [k.model_dump() for k in k5],
        "account": {
            "available_cash": acct.available_cash,
            "frozen_cash": acct.frozen_cash,
            "total_equity": acct.total_equity,
            "total_pnl": acct.total_pnl,
            "total_pnl_pct": acct.total_pnl_pct,
            "trading_day": acct.trading_day,
            "t_plus_1_enabled": acct.t_plus_1_enabled,
        },
        "position_for_symbol": pos.model_dump() if pos else None,
        "all_positions": [p.model_dump() for p in acct.positions],
        "open_orders": [o.model_dump() for o in open_orders],
    }


async def dispatch_agent_tool(
    mgr: MarketManager,
    tool_name: str,
    arguments: dict[str, Any],
    model_id: str = "external-llm",
) -> dict[str, Any]:
    source = f"MODEL:{model_id}" if not model_id.startswith("MODEL:") else model_id

    if tool_name == "get_market_observation":
        sym = arguments.get("symbol") or mgr.active_symbol
        await mgr.ensure_symbol(sym)
        return build_agent_observation(mgr, sym)

    if tool_name == "get_company_financials":
        sym = arguments.get("symbol") or mgr.active_symbol
        fin = await mgr.get_financials_async(sym)
        return fin.model_dump()

    if tool_name == "get_market_breadth":
        lim = int(arguments.get("limit", 12))
        breadth = await mgr.get_market_breadth_async(pool_limit=lim)
        return breadth.model_dump()

    if tool_name == "get_capital_flow":
        sym = arguments.get("symbol") or mgr.active_symbol
        days = int(arguments.get("days", 10))
        cf = await mgr.get_capital_flow_async(sym, days=days)
        return cf.model_dump()

    if tool_name == "get_margin_and_lhb":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_margin_and_lhb_async(sym)
        return res.model_dump()

    if tool_name == "get_microstructure_analytics":
        sym = arguments.get("symbol") or mgr.active_symbol
        meta = await mgr.ensure_symbol(sym)
        return mgr.get_microstructure_analytics(meta.symbol).model_dump()

    if tool_name == "get_account_tca":
        return mgr.get_account_tca().model_dump()

    if tool_name == "get_margin_account":
        return mgr.get_margin_status().model_dump()

    if tool_name == "repay_margin_debt":
        res = await mgr.repay_margin_debt(float(arguments["amount"]))
        return res.model_dump()

    if tool_name == "get_sector_flows":
        res = await mgr.get_sector_flows_async(
            board_type=str(arguments.get("board_type", "INDUSTRY")),
            limit=int(arguments.get("limit", 12)),
        )
        return res.model_dump()

    if tool_name == "get_abnormal_monitor":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_abnormal_monitor_async(sym)
        return res.model_dump()

    if tool_name == "get_quant_factors":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_quant_factors_async(sym)
        return res.model_dump()

    if tool_name == "run_portfolio_stress_test":
        shocks = arguments.get("shock_pcts")
        res = await mgr.run_portfolio_stress_test_async(shock_pcts=shocks)
        return res.model_dump()

    if tool_name == "get_trading_journal":
        return mgr.get_trading_journal().model_dump()

    if tool_name == "analyze_pairs_spread":
        from backend.models import PairsAnalyzeRequest

        preq = PairsAnalyzeRequest(
            symbol_a=arguments["symbol_a"],
            symbol_b=arguments["symbol_b"],
            lookback_days=int(arguments.get("lookback_days", 60)),
            entry_z=float(arguments.get("entry_z", 2.0)),
        )
        res = await mgr.analyze_pairs_async(preq)
        return res.model_dump()

    if tool_name == "list_sub_accounts":
        return mgr.list_sub_accounts(sort_by_pnl=bool(arguments.get("sort_by_pnl", True))).model_dump()

    if tool_name == "get_correlation_matrix":
        from backend.models import CorrelationMatrixRequest

        creq = CorrelationMatrixRequest(
            symbols=arguments.get("symbols") or [],
            lookback_days=int(arguments.get("lookback_days", 60)),
        )
        res = await mgr.get_correlation_matrix_async(creq)
        return res.model_dump()

    if tool_name == "rebalance_portfolio":
        from backend.models import RebalanceRequest

        rreq = RebalanceRequest(
            weighting_mode=str(arguments.get("weighting_mode", "INVERSE_VOL")).upper(),  # type: ignore[arg-type]
            symbols=arguments.get("symbols") or [],
            target_weights=arguments.get("target_weights") or {},
            cash_reserve_pct=float(arguments.get("cash_reserve_pct", 5.0)),
            liquidate_unlisted=bool(arguments.get("liquidate_unlisted", False)),
            dry_run=bool(arguments.get("dry_run", True)),
            source=source,
        )
        res = await mgr.rebalance_portfolio_async(rreq)
        return res.model_dump()

    if tool_name == "get_chip_profile":
        sym = arguments.get("symbol") or mgr.active_symbol
        bins = int(arguments.get("bins", 40))
        res = await mgr.get_chip_profile_async(sym, num_bins=bins)
        return res.model_dump()

    if tool_name == "create_alert_rule":
        from backend.models import AlertRuleCreateRequest

        areq = AlertRuleCreateRequest(
            symbol=arguments["symbol"],
            metric=str(arguments["metric"]).upper(),  # type: ignore[arg-type]
            threshold=float(arguments.get("threshold", 0.0)),
            one_shot=bool(arguments.get("one_shot", True)),
            cooldown_sec=float(arguments.get("cooldown_sec", 60.0)),
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_alert_rule(areq)
        return rec.model_dump()

    if tool_name == "run_walk_forward_backtest":
        from backend.engine.walkforward import run_walk_forward_validation
        from backend.models import WalkForwardRequest

        sym = arguments.get("symbol") or mgr.active_symbol
        meta = await mgr.ensure_symbol(sym)
        bars = await mgr.get_klines_async(meta.symbol, period=str(arguments.get("period", "1d")))
        wreq = WalkForwardRequest(
            symbol=meta.symbol,
            strategy=str(arguments.get("strategy", "MA_CROSS")).upper(),  # type: ignore[arg-type]
            folds=int(arguments.get("folds", 3)),
            metric=str(arguments.get("metric", "sharpe_ratio")),  # type: ignore[arg-type]
        )
        return run_walk_forward_validation(bars, name=meta.name, req=wreq, fee_config=mgr.account.fee_config).model_dump()

    if tool_name == "run_monte_carlo_backtest":
        from backend.engine.walkforward import run_monte_carlo_simulation
        from backend.models import MonteCarloRequest

        sym = arguments.get("symbol") or mgr.active_symbol
        meta = await mgr.ensure_symbol(sym)
        bars = await mgr.get_klines_async(meta.symbol, period=str(arguments.get("period", "1d")))
        mreq = MonteCarloRequest(
            symbol=meta.symbol,
            strategy=str(arguments.get("strategy", "MA_CROSS")).upper(),  # type: ignore[arg-type]
            simulations=int(arguments.get("simulations", 500)),
            ruin_threshold_pct=float(arguments.get("ruin_threshold_pct", 20.0)),
        )
        return run_monte_carlo_simulation(bars, name=meta.name, req=mreq, fee_config=mgr.account.fee_config).model_dump()

    if tool_name == "get_compliance_report":
        return mgr.get_compliance_report().model_dump()

    if tool_name == "get_corporate_calendar":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_corporate_calendar_async(sym)
        return res.model_dump()

    if tool_name == "create_grid_strategy":
        from backend.models import CreateGridRequest

        greq = CreateGridRequest(
            symbol=arguments["symbol"],
            lower_price=float(arguments["lower_price"]),
            upper_price=float(arguments["upper_price"]),
            grid_levels=int(arguments.get("grid_levels", 6)),
            shares_per_grid=int(arguments.get("shares_per_grid", 200)),
            max_total_trades=int(arguments.get("max_total_trades", 20)),
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_grid_order(greq)
        return rec.model_dump()

    if tool_name == "create_pairs_trigger":
        from backend.models import CreatePairsAlgoRequest

        preq = CreatePairsAlgoRequest(
            symbol_a=arguments["symbol_a"],
            symbol_b=arguments["symbol_b"],
            trigger_ratio_op=str(arguments["trigger_ratio_op"]).upper(),  # type: ignore[arg-type]
            trigger_ratio=float(arguments["trigger_ratio"]),
            action_on_trigger=str(arguments.get("action_on_trigger", "BUY_A_SELL_B")).upper(),  # type: ignore[arg-type]
            qty_a=int(arguments.get("qty_a", 0)),
            qty_b=int(arguments.get("qty_b", 0)),
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_pairs_algo(preq)
        return rec.model_dump()

    if tool_name == "get_orderflow_footprint":
        sym = arguments.get("symbol") or mgr.active_symbol
        lim = int(arguments.get("limit", 200))
        res = await mgr.get_orderflow_footprint_async(sym, limit=lim)
        return res.model_dump()

    if tool_name == "get_mtf_confluence":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_mtf_confluence_async(sym)
        return res.model_dump()

    if tool_name == "simulate_execution_schedule":
        from backend.models import ExecutionSimRequest

        ereq = ExecutionSimRequest(
            symbol=arguments["symbol"],
            side=Side(str(arguments.get("side", "BUY")).upper()),
            quantity=int(arguments["quantity"]),
            horizon_minutes=float(arguments.get("horizon_minutes", 30.0)),
            slices=int(arguments.get("slices", 10)),
            urgency=str(arguments.get("urgency", "BALANCED")).upper(),  # type: ignore[arg-type]
        )
        res = await mgr.simulate_execution_schedule_async(ereq)
        return res.model_dump()

    if tool_name == "optimize_portfolio_weights":
        from backend.models import PortfolioOptimizeRequest

        oreq = PortfolioOptimizeRequest(
            symbols=arguments.get("symbols") or [],
            objective=str(arguments.get("objective", "RISK_PARITY")).upper(),  # type: ignore[arg-type]
            lookback_days=int(arguments.get("lookback_days", 90)),
            max_weight_pct=float(arguments.get("max_weight_pct", 50.0)),
        )
        res = await mgr.optimize_portfolio_async(oreq)
        return res.model_dump()

    if tool_name == "get_rrg_rotation":
        from backend.models import RrgRequest

        rreq = RrgRequest(
            symbols=arguments.get("symbols") or [],
            benchmark=str(arguments.get("benchmark", "sh000300")),
            tail_length=int(arguments.get("tail_length", 6)),
        )
        res = await mgr.get_rrg_rotation_async(rreq)
        return res.model_dump()

    if tool_name == "get_alpha_leaderboard":
        from backend.models import AlphaRankRequest

        areq = AlphaRankRequest(
            symbols=arguments.get("symbols") or [],
            preset=str(arguments.get("preset", "BALANCED_ALPHA")).upper(),  # type: ignore[arg-type]
            top_k=int(arguments.get("top_k", 3)),
        )
        res = await mgr.get_alpha_leaderboard_async(areq)
        return res.model_dump()

    if tool_name == "get_short_positions":
        return mgr.get_short_book().model_dump()

    if tool_name == "short_sell_margin":
        from backend.models import ShortSellRequest

        sreq = ShortSellRequest(
            symbol=arguments["symbol"],
            quantity=int(arguments["quantity"]),
            price=float(arguments["price"]) if arguments.get("price") is not None else None,
            source=source,
            reason=str(arguments.get("reason", "")),
        )
        res = await mgr.short_sell_async(sreq)
        return res.model_dump()

    if tool_name == "buy_to_cover_margin":
        from backend.models import BuyToCoverRequest

        creq = BuyToCoverRequest(
            symbol=arguments["symbol"],
            quantity=int(arguments["quantity"]),
            price=float(arguments["price"]) if arguments.get("price") is not None else None,
            source=source,
            reason=str(arguments.get("reason", "")),
        )
        res = await mgr.buy_to_cover_async(creq)
        return res.model_dump()

    if tool_name == "get_stock_volume_profile":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_stock_volume_profile_async(sym)
        return res.model_dump()

    if tool_name == "get_market_attention":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_market_attention_async(sym)
        return res.model_dump()

    if tool_name == "get_ths_hot_rank":
        lim = int(arguments.get("limit", 30))
        res = await mgr.get_ths_hot_rank_async(limit=lim)
        return res.model_dump()

    if tool_name == "get_sector_contagion":
        return mgr.get_sector_contagion().model_dump()

    if tool_name == "get_sim_lhb":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_sim_lhb_async(sym)
        return res.model_dump()

    if tool_name == "get_market_regime":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_market_regime_async(sym)
        return res.model_dump()

    if tool_name == "get_chart_patterns":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_chart_patterns_async(sym)
        return res.model_dump()

    if tool_name == "get_shortline_radar":
        res = mgr.get_shortline_radar(
            symbol=arguments.get("symbol"),
            event_type=arguments.get("event_type"),
            limit=int(arguments.get("limit", 30)),
        )
        return res.model_dump()

    if tool_name == "get_emotion_cycle":
        res = await mgr.get_emotion_cycle_async()
        return res.model_dump()

    if tool_name == "get_portfolio_attribution":
        return mgr.get_portfolio_attribution().model_dump()

    if tool_name == "hydrate_hot_stocks":
        from backend.models import HydrateHotStocksRequest

        hreq = HydrateHotStocksRequest(
            limit=int(arguments.get("limit", 5)),
            cap_tiers=list(arguments.get("cap_tiers") or ["MICRO", "SMALL", "MID"]),
            add_to_watchlist=bool(arguments.get("add_to_watchlist", False)),
        )
        res = await mgr.hydrate_hot_stocks_async(hreq)
        return res.model_dump()

    if tool_name == "get_impact_matrix":
        from backend.models import ImpactMatrixRequest

        ireq = ImpactMatrixRequest(
            symbols=list(arguments.get("symbols") or []),
            order_rmb=float(arguments.get("order_rmb", 1_000_000.0)),
            hydrate_real_volume=bool(arguments.get("hydrate_real_volume", True)),
        )
        res = await mgr.compute_impact_matrix_async(ireq)
        return res.model_dump()

    if tool_name == "configure_circuit_breaker":
        from backend.models import CircuitBreakerConfigRequest

        creq = CircuitBreakerConfigRequest(**{k: v for k, v in arguments.items() if v is not None})
        res = await mgr.configure_circuit_breaker_async(creq)
        return res.model_dump()

    if tool_name == "get_sim_capital_flow":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_sim_capital_flow_async(sym)
        return res.model_dump()

    if tool_name == "create_board_sniper":
        from backend.models import CreateBoardSniperRequest

        breq = CreateBoardSniperRequest(
            symbol=arguments["symbol"],
            mode=str(arguments.get("mode", "SWEEP_BOARD")).upper(),  # type: ignore[arg-type]
            quantity=int(arguments["quantity"]),
            trigger_pct_of_limit=float(arguments.get("trigger_pct_of_limit", 98.8)),
            max_ask_lots_to_fire=int(arguments.get("max_ask_lots_to_fire", 800)),
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_board_sniper_order(breq)
        return rec.model_dump()

    if tool_name == "get_key_levels":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_key_levels_async(sym)
        return res.model_dump()

    if tool_name == "inject_sim_catalyst":
        from backend.models import CatalystShockRequest

        creq = CatalystShockRequest(
            symbol=arguments["symbol"],
            catalyst_type=str(arguments.get("catalyst_type", "POLICY_TAILWIND")).upper(),  # type: ignore[arg-type]
            intensity=float(arguments.get("intensity", 1.0)),
            headline=str(arguments.get("headline", "")),
            propagate_to_sector=bool(arguments.get("propagate_to_sector", True)),
        )
        res = await mgr.inject_catalyst_async(creq)
        return res.model_dump()

    if tool_name == "create_sniper_order":
        from backend.models import CreateSniperRequest

        sreq = CreateSniperRequest(
            symbol=arguments["symbol"],
            side=Side(arguments["side"].upper()),
            total_quantity=int(arguments["total_quantity"]),
            limit_price=float(arguments["limit_price"]),
            max_slice_lots=int(arguments.get("max_slice_lots", 30)),
            min_sweep_lots=int(arguments.get("min_sweep_lots", 1)),
            timeout_sec=float(arguments.get("timeout_sec", 300.0)),
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_sniper_order(sreq)
        return rec.model_dump()

    if tool_name == "screen_market":
        from backend.models import ScreenerRequest

        sreq = ScreenerRequest(**{k: v for k, v in arguments.items() if v is not None})
        res = await mgr.run_screener_async(sreq)
        return res.model_dump()

    if tool_name == "place_basket_order":
        from backend.models import BasketOrderRequest

        breq = BasketOrderRequest(
            legs=arguments.get("legs") or [],
            dry_run=bool(arguments.get("dry_run", False)),
            atomic_precheck=bool(arguments.get("atomic_precheck", False)),
            source=source,
            reason=str(arguments.get("reason", "")),
        )
        res = await mgr.execute_basket_order(breq)
        return res.model_dump()

    if tool_name == "run_strategy_backtest":
        from backend.engine.backtest import run_kline_backtest
        from backend.models import BacktestRequest

        sym = arguments.get("symbol") or mgr.active_symbol
        meta = await mgr.ensure_symbol(sym)
        bt_req = BacktestRequest(
            symbol=meta.symbol,
            strategy=str(arguments.get("strategy", "MA_CROSS")).upper(),  # type: ignore[arg-type]
            period=str(arguments.get("period", "1d")),  # type: ignore[arg-type]
            slippage_bps=float(arguments.get("slippage_bps", 5.0)),
            stop_loss_pct=float(arguments["stop_loss_pct"]) if arguments.get("stop_loss_pct") is not None else None,
            take_profit_pct=float(arguments["take_profit_pct"]) if arguments.get("take_profit_pct") is not None else None,
        )
        bars = await mgr.get_klines_async(meta.symbol, period=bt_req.period)
        return run_kline_backtest(bars, name=meta.name, req=bt_req, fee_config=mgr.account.fee_config).model_dump()

    if tool_name == "optimize_backtest_strategy":
        from backend.engine.backtest import run_parameter_optimization
        from backend.models import BacktestOptimizeRequest

        sym = arguments.get("symbol") or mgr.active_symbol
        meta = await mgr.ensure_symbol(sym)
        opt_req = BacktestOptimizeRequest(
            symbol=meta.symbol,
            strategy=str(arguments.get("strategy", "MA_CROSS")).upper(),  # type: ignore[arg-type]
            period=str(arguments.get("period", "1d")),  # type: ignore[arg-type]
            metric=str(arguments.get("metric", "sharpe_ratio")),  # type: ignore[arg-type]
        )
        bars = await mgr.get_klines_async(meta.symbol, period=opt_req.period)
        return run_parameter_optimization(bars, name=meta.name, req=opt_req, fee_config=mgr.account.fee_config).model_dump()

    if tool_name == "run_portfolio_backtest":
        import asyncio
        from backend.engine.backtest import run_portfolio_backtest
        from backend.models import PortfolioBacktestRequest

        raw_syms = arguments.get("symbols") or ["sh600519", "sz000001"]
        norm_syms: list[str] = []
        names_map: dict[str, str] = {}
        for s in raw_syms:
            meta = await mgr.ensure_symbol(s)
            if meta.symbol not in norm_syms:
                norm_syms.append(meta.symbol)
                names_map[meta.symbol] = meta.name
        period = str(arguments.get("period", "1d"))
        bar_lists = await asyncio.gather(*(mgr.get_klines_async(s, period=period) for s in norm_syms))
        bars_map = {s: bl for s, bl in zip(norm_syms, bar_lists) if len(bl) >= 25}
        p_req = PortfolioBacktestRequest(
            symbols=list(bars_map.keys()),
            strategy=str(arguments.get("strategy", "MA_CROSS")).upper(),  # type: ignore[arg-type]
            period=period,  # type: ignore[arg-type]
        )
        return run_portfolio_backtest(bars_map, names_map, p_req, fee_config=mgr.account.fee_config).model_dump()

    if tool_name == "preview_order_liquidity":
        sym = arguments["symbol"]
        await mgr.ensure_symbol(sym)
        req = PlaceOrderRequest(
            symbol=sym,
            side=Side(arguments["side"].upper()),
            order_type=OrderType(arguments.get("order_type", "LIMIT").upper()),
            price=arguments.get("price"),
            quantity=int(arguments["quantity"]),
            source=source,
        )
        return mgr.preview_order(req).model_dump()

    if tool_name == "place_order":
        sym = arguments["symbol"]
        await mgr.ensure_symbol(sym)
        req = PlaceOrderRequest(
            symbol=sym,
            side=Side(arguments["side"].upper()),
            order_type=OrderType(arguments.get("order_type", "LIMIT").upper()),
            price=arguments.get("price"),
            quantity=int(arguments["quantity"]),
            display_quantity=int(arguments["display_quantity"]) if arguments.get("display_quantity") else None,
            source=source,
            reason=str(arguments.get("reason", "")),
        )
        rec = await mgr.place_order(req)
        return rec.model_dump()

    if tool_name == "cancel_order":
        rec = await mgr.cancel_order(arguments["order_id"], source=source)
        return rec.model_dump()

    if tool_name == "create_conditional_order":
        req = CreateConditionalOrderRequest(
            symbol=arguments["symbol"],
            side=Side(arguments["side"].upper()),
            trigger_op=arguments["trigger_op"].upper(),
            trigger_price=float(arguments["trigger_price"]),
            quantity=int(arguments["quantity"]),
            order_type=OrderType(arguments.get("order_type", "BEST_5_IOC").upper()),
            limit_price=float(arguments["limit_price"]) if arguments.get("limit_price") else None,
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_conditional_order(req)
        return rec.model_dump()

    if tool_name == "create_twap_order":
        req = CreateTwapRequest(
            symbol=arguments["symbol"],
            side=Side(arguments["side"].upper()),
            total_quantity=int(arguments["total_quantity"]),
            slices=int(arguments.get("slices", 5)),
            interval_sec=float(arguments.get("interval_sec", 3.0)),
            order_type=OrderType(arguments.get("order_type", "BEST_5_IOC").upper()),
            limit_price=float(arguments["limit_price"]) if arguments.get("limit_price") else None,
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_twap_order(req)
        return rec.model_dump()

    if tool_name == "create_pov_order":
        from backend.models import CreatePovRequest

        req = CreatePovRequest(
            symbol=arguments["symbol"],
            side=Side(arguments["side"].upper()),
            total_quantity=int(arguments["total_quantity"]),
            participation_rate_pct=float(arguments.get("participation_rate_pct", 15.0)),
            max_slice_lots=int(arguments.get("max_slice_lots", 50)),
            order_type=OrderType(arguments.get("order_type", "BEST_5_IOC").upper()),
            limit_price=float(arguments["limit_price"]) if arguments.get("limit_price") else None,
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_pov_order(req)
        return rec.model_dump()

    if tool_name == "create_trailing_stop_order":
        from backend.models import CreateTrailingStopRequest

        req = CreateTrailingStopRequest(
            symbol=arguments["symbol"],
            side=Side(arguments.get("side", "SELL").upper()),
            quantity=int(arguments["quantity"]),
            trail_pct=float(arguments.get("trail_pct", 2.0)),
            activation_price=float(arguments["activation_price"]) if arguments.get("activation_price") else None,
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_trailing_stop_order(req)
        return rec.model_dump()

    if tool_name == "create_vwap_order":
        from backend.models import CreateVwapRequest

        req = CreateVwapRequest(
            symbol=arguments["symbol"],
            side=Side(arguments["side"].upper()),
            total_quantity=int(arguments["total_quantity"]),
            slices=int(arguments.get("slices", 6)),
            interval_sec=float(arguments.get("interval_sec", 3.0)),
            profile=str(arguments.get("profile", "ASHARE_U")).upper(),  # type: ignore[arg-type]
            source=source,
            note=str(arguments.get("note", "")),
        )
        rec = await mgr.create_vwap_order(req)
        return rec.model_dump()

    if tool_name == "calibrate_sim_from_live":
        from backend.models import LiveCalibrationRequest

        req = LiveCalibrationRequest(
            symbols=[str(s) for s in (arguments.get("symbols") or [])],
            include_hot_top_n=int(arguments.get("include_hot_top_n", 6)),
            sync_prices=bool(arguments.get("sync_prices", False)),
            refresh_profiles=bool(arguments.get("refresh_profiles", True)),
        )
        res = await mgr.calibrate_sim_from_live_async(req)
        return res.model_dump()

    if tool_name == "get_live_calibration_report":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        return mgr.get_live_calibration_report(symbols=syms).model_dump()

    if tool_name == "start_live_market_recording":
        from backend.models import RecordingStartRequest

        req = RecordingStartRequest(
            symbols=[str(s) for s in (arguments.get("symbols") or [])],
            max_frames=int(arguments.get("max_frames", 600)),
            note=str(arguments.get("note", "")),
            source_mode="LIVE",
        )
        res = await mgr.start_recording(req)
        return res.model_dump()

    if tool_name == "get_live_market_wind":
        return mgr.get_live_market_wind().model_dump()

    if tool_name == "sync_live_market_wind":
        from backend.models import LiveWindSyncRequest

        req = LiveWindSyncRequest(
            mirror_live_wind=arguments.get("mirror_live_wind"),
            live_shadow_enabled=arguments.get("live_shadow_enabled"),
            shadow_strength=float(arguments["shadow_strength"]) if arguments.get("shadow_strength") is not None else None,
            refresh_now=bool(arguments.get("refresh_now", True)),
        )
        res = await mgr.sync_live_market_wind_async(req)
        return res.model_dump()

    if tool_name == "get_live_orderbook_radar":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_live_orderbook_radar_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", True)),
            source_mode=str(arguments.get("source_mode", "LIVE")),
        )
        return res.model_dump()

    if tool_name == "get_market_impact_curve":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_impact_curve_async(sym, source_mode=str(arguments.get("source_mode", "AUTO")))
        return res.model_dump()

    if tool_name == "get_streak_ladder":
        res = await mgr.get_streak_ladder_async(force_refresh=bool(arguments.get("force_refresh", False)))
        return res.model_dump()

    if tool_name == "get_sim_fidelity_history":
        return mgr.get_sim_fidelity_history().model_dump()

    if tool_name == "sync_live_intraday":
        from backend.models import SyncLiveIntradayRequest

        req = SyncLiveIntradayRequest(
            symbols=[str(s) for s in (arguments.get("symbols") or [])],
            skip_user_active=bool(arguments.get("skip_user_active", True)),
        )
        res = await mgr.sync_live_intraday_async(req)
        return res.model_dump()

    if tool_name == "get_orb_vwap_scanner":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_orb_scanner_async(
            symbols=syms,
            source_mode=str(arguments.get("source_mode", "LIVE")),
            refresh_live=bool(arguments.get("refresh_live", True)),
        )
        return res.model_dump()

    if tool_name == "calculate_smart_order_size":
        from backend.models import SmartOrderSizeRequest

        req = SmartOrderSizeRequest(
            symbol=arguments["symbol"],
            side=Side(str(arguments.get("side", "BUY")).upper()),
            risk_budget_pct=float(arguments.get("risk_budget_pct", 1.5)),
            stop_loss_pct=float(arguments.get("stop_loss_pct", 3.0)),
            max_slippage_bps=float(arguments.get("max_slippage_bps", 25.0)),
            max_book_participation_pct=float(arguments.get("max_book_participation_pct", 35.0)),
            target_notional_rmb=float(arguments["target_notional_rmb"]) if arguments.get("target_notional_rmb") else None,
            source_mode=str(arguments.get("source_mode", "AUTO")).upper(),  # type: ignore[arg-type]
        )
        res = await mgr.compute_smart_order_size_async(req)
        return res.model_dump()

    if tool_name == "get_execution_quality":
        return mgr.get_execution_quality().model_dump()

    if tool_name == "get_stylized_facts":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_stylized_facts_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", True)),
        )
        return res.model_dump()

    if tool_name == "get_correlation_fidelity":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_correlation_fidelity_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", True)),
        )
        return res.model_dump()

    if tool_name == "get_intraday_regime_profile":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_intraday_regime_profile_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", True)),
        )
        return res.model_dump()

    if tool_name == "get_exchange_surveillance":
        return mgr.get_surveillance_status().model_dump()

    if tool_name == "get_orderbook_fidelity":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_orderbook_fidelity_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", True)),
        )
        return res.model_dump()

    if tool_name == "get_auction_state":
        sym = arguments.get("symbol") or mgr.active_symbol
        res = await mgr.get_auction_state_async(sym)
        return res.model_dump()

    if tool_name == "get_realism_scorecard":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_realism_scorecard_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", False)),
        )
        return res.model_dump()

    if tool_name == "heal_sim_realism":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.heal_sim_realism_async(symbols=syms)
        return res.model_dump()

    if tool_name == "get_tape_fidelity":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_tape_fidelity_async(
            symbols=syms,
            refresh_live=bool(arguments.get("refresh_live", False)),
        )
        return res.model_dump()

    if tool_name == "get_realism_history":
        if bool(arguments.get("run_watchdog_now", False)):
            await mgr.run_realism_watchdog_once_async()
        return mgr.get_realism_history().model_dump()

    if tool_name == "get_market_tactical_scanner":
        lim = int(arguments.get("limit") or 20)
        return mgr.get_market_tactical_scanner(limit=lim).model_dump()

    if tool_name == "get_tactical_orderflow":
        sym = str(arguments.get("symbol") or mgr.active_symbol)
        res = await mgr.get_tactical_orderflow_async(sym)
        return res.model_dump()

    if tool_name == "set_kline_campaign_stage":
        from backend.models import SetCampaignStageRequest

        sym = str(arguments.get("symbol") or mgr.active_symbol)
        st = str(arguments.get("stage") or "BOX_ACCUMULATION")
        res = await mgr.set_kline_campaign_stage_async(SetCampaignStageRequest(symbol=sym, stage=st))
        return res.model_dump()

    if tool_name == "get_kline_campaign":
        sym = str(arguments.get("symbol") or mgr.active_symbol)
        res = await mgr.get_kline_campaign_async(sym)
        return res.model_dump()

    if tool_name == "simulate_multi_days":
        from backend.models import SimulateDaysRequest

        req = SimulateDaysRequest(
            days=max(1, min(60, int(arguments.get("days", 10)))),
            symbols=[str(s) for s in (arguments.get("symbols") or [])],
        )
        res = await mgr.simulate_multi_days_async(req)
        return res.model_dump()

    if tool_name == "get_market_kline_audit":
        syms = [str(s) for s in (arguments.get("symbols") or [])] or None
        res = await mgr.get_market_kline_audit_async(symbols=syms)
        return res.model_dump()

    if tool_name == "get_mainline_rotation":
        return mgr.get_mainline_rotation().model_dump()

    if tool_name == "sim_step":
        sym = arguments.get("symbol") or mgr.active_symbol
        steps = max(1, min(100, int(arguments.get("steps", 5))))
        await mgr.apply_control(SimControlRequest(symbol=sym, step_ticks=steps))
        return build_agent_observation(mgr, sym)

    raise ValueError(f"未知的工具名称: {tool_name}")
