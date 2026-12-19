# 规则策略竞技场与模型接口

这一版只接入模拟内核、HTTP 服务和 Python SDK。不会连接券商、加载模型或向模型供应商发请求。内置六个参赛者均为规则策略，初始处于暂停状态。外部模型通过独立的第七个席位参与。模拟器不替客户端选择供应商或保管密钥。

## 参赛规则

每个席位初始模拟资金 100 万元。参赛者和用户在同一个 A 股订单簿成交，分别冻结、结算、滚动可卖持仓。委托进入原有的价格笼子、交易单位、涨跌幅、自成交防止和监管流程。手续费只在实际成交时计提。参与会影响模拟盘口，暂停策略后尝试撤销该策略挂单，已成交的仓位保留。竞价期间不可撤的委托按原规则继续处理。

| 策略 ID | 观察依据 |
| --- | --- |
| lob_mm | 五档委托失衡、价差、主动成交，倾向被动报价 |
| hotmoney_mom | 五分钟动量、当日涨幅、成交方向 |
| value_meanrev | 相对成交均价的折价与短期企稳信号 |
| microprice_mm | 最优档买卖量推算的微价、五档失衡与单边成交压力 |
| hot_board_relay | 候选池内的行业表现、个股相对强度与动量 |
| mainforce_shadow | 成交方向和价格背离，并过滤异常挂单 |
| model | 单独授权的外部模型席位，不参与自动策略调度 |

策略沿用旧版标识，按新版公开盘口重新计算。没有市盈率数据时不估造估值；均价回归只看价格和成交。自动扫描最多 8 只已进入完整撮合的自选 A 股，并照看已有持仓。可指定一只 A 股作为单独的交易范围。行情快进保留必要盘口。每轮轮换机器人先后顺序。

以下参数为模拟器假设。默认单股上限为权益的 35%，下单时计入同股待成交买单。每个席位最多 20 笔活动单，一分钟内累计申报和撤销达到 120 笔后暂停新增委托。日亏损达到 5% 或峰值回撤达到 15% 时，停机并尝试撤单。日亏损限制在次日解除，但仍需手动启动；累计回撤停机需要重置该席位。

排名按各自起点以来的收益率计算，用户收益扣除产品申赎。参赛者胜率按整次持仓平仓计算，无平仓时返回 null。滑点基于申报时盘口中间价，加权汇总实际成交。历史记录最多 240 点，按模拟分钟采样，并记录身份与席位轮次。切换身份后只返回该身份下的采样点。不同起点与重置轮次的成绩不应直接拼成连续净值。

## 服务接口

启动本地模拟器后，通过 `http://127.0.0.1:8765` 访问。默认提供本地单用户服务。model_id 用于区分要处理的席位，不提供网络身份认证。只把工具列表交给外部模型，管理权限保留在本地客户端。

| 请求 | 行为 |
| --- | --- |
| GET /api/v1/arena/status | 参赛状态与排名 |
| GET /api/v1/arena/history | 模拟时钟、权益、收益率和轮次 |
| POST /api/v1/arena/toggle | bot_id、enabled，选填 symbol。all 只影响内置策略 |
| POST /api/v1/arena/config | bot_id，选填 aggressiveness（0.3–2.5）、max_position_pct（10–95）、focus_symbol（空字符串解除指定） |
| POST /api/v1/arena/step | 在连续竞价时手动决策一轮，不推进模拟时钟 |
| POST /api/v1/arena/reset?bot_id=lob_mm | 清空指定席位的模拟账本，轮次加一。仍有不可撤挂单时拒绝重置 |
| GET /api/v1/agent/tools | 当前可用的函数调用描述 |
| GET /api/v1/agent/observation/{symbol} | 完整撮合标的的公开五档和最近成交，五档量以股计，分笔量以手计 |
| POST /api/v1/agent/execute | 使用 model_id、tool_name 和 arguments 执行一项工具调用 |
| GET /api/v1/agent/logs | 最近调用的时间、工具、是否成功和委托编号 |

也可通过 `/api/x/arena` 和 `/api/x/agent` 使用同名 action。读取状态、历史、工具或行情可用 GET，更改状态、执行工具使用 POST。共享 Python 内核的调用方式为 `simcore.api.call(engine, "arena", args)` 和 `simcore.api.call(engine, "agent", args)`。

## Python 接入

下例只读，不开启自动策略或模型模拟交易。先在模拟器中打开所选股票。

```python
from sdk.sim_client import ThsSimClient

with ThsSimClient(model_id="local-research") as client:
    print(client.get_arena_status())
    print(client.get_llm_tools())
    print(client.get_observation("sz000001"))
    print(client.model_account())
```

本地操作者可通过 `client.arena_toggle("model", True, "sz000001")` 单独启用并限定模型席位，暂停用 `client.arena_toggle("model", False)`。启用后重新读取工具描述与 `model_account()` 中的 epoch。交易工具只访问该独立模拟账户，不能调用用户账户、实时行情交易、模拟控制或管理接口。

- 试算使用 `preview_order_liquidity`。输入 symbol、side（BUY 或 SELL）、quantity（股）、order_type，限价单需填写 price。可用委托类型随标的返回。
- 模拟报单使用 `place_order`，另需 epoch 和 client_order_id。模拟撤单使用 `cancel_order`、order_id、epoch 和新的 client_order_id。
- 同一调用重试须复用原请求编号和参数。成功回执按轮次缓存，重试返回原始回执，最新成交状态通过 `get_orders` 查询。每轮上限 4,096 个成功的写请求，重置后拒绝旧轮次请求。
- 原版 SDK 中 `place_order` 等旧服务专用方法不用于模型席位。新版使用 `model_preview`、`model_order` 和 `model_cancel`。
