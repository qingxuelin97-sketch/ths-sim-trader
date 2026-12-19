from __future__ import annotations

"""
THS-Sim Python SDK — 用于将大模型 (LLM Agent)、强化学习 (RL) 或量化策略直接接入高拟真 A 股盘口模拟盘。
支持：
- 读取十档实时盘口深度与精确流动性余量
- 下单前流动性与滑点预检 (preview_order)
- 下单 (LIMIT / BEST_5_IOC / BEST_5_LIMIT / MARKET_IOC / LIMIT_IOC / LIMIT_FOK)
- 撤单与查询挂单排队前方手数 (queue_ahead)
- 同步单步推进仿真 (sim_step) 与获取 LLM Function-Calling Schema
"""

from typing import Any, Optional
import httpx

class ThsSimClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8765", model_id: str = "python-model"):
        self.base_url = base_url.rstrip("/")
        self.model_id = model_id
        self.source = model_id if model_id.startswith("MODEL:") else f"MODEL:{model_id}"
        self._client = httpx.Client(base_url=self.base_url, timeout=15.0)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ThsSimClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def get_status(self) -> dict[str, Any]:
        return self._client.get("/api/v1/status").json()

    def get_observation(self, symbol: str) -> dict[str, Any]:
        """一次性获取模型决策所需的完整盘口、逐笔、账户、T+1持仓和排队挂单信息。"""
        r = self._client.get(f"/api/v1/agent/observation/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_orderbook(self, symbol: str) -> dict[str, Any]:
        r = self._client.get(f"/api/v1/market/orderbook/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_financials(self, symbol: str) -> dict[str, Any]:
        """获取上市公司真实 F10 财务报表、主营构成、估值与公司概况。"""
        r = self._client.get(f"/api/v1/market/financials/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_account(self) -> dict[str, Any]:
        r = self._client.get("/api/v1/account")
        r.raise_for_status()
        return r.json()

    def get_orders(self, active_only: bool = False, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"active_only": active_only}
        if symbol:
            params["symbol"] = symbol
        r = self._client.get("/api/v1/orders", params=params)
        r.raise_for_status()
        return r.json()["orders"]

    def preview_order(
        self,
        symbol: str,
        side: str,
        quantity: int,
        price: Optional[float] = None,
        order_type: str = "LIMIT",
    ) -> dict[str, Any]:
        payload = {
            "symbol": symbol,
            "side": side.upper(),
            "order_type": order_type.upper(),
            "price": price,
            "quantity": quantity,
            "source": self.source,
        }
        r = self._client.post("/api/v1/orders/preview", json=payload)
        r.raise_for_status()
        return r.json()

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: int,
        price: Optional[float] = None,
        order_type: str = "LIMIT",
        reason: str = "",
        use_margin: bool = False,
        client_order_id: Optional[str] = None,
    ) -> dict[str, Any]:
        payload = {
            "symbol": symbol,
            "side": side.upper(),
            "order_type": order_type.upper(),
            "price": price,
            "quantity": quantity,
            "use_margin": use_margin,
            "client_order_id": client_order_id,
            "source": self.source,
            "reason": reason,
        }
        r = self._client.post("/api/v1/orders", json=payload)
        r.raise_for_status()
        return r.json()

    def get_margin_status(self) -> dict[str, Any]:
        """获取两融账户状态、维持担保比例与剩余可融资额度。"""
        r = self._client.get("/api/v1/account/margin")
        r.raise_for_status()
        return r.json()

    def configure_margin(self, enabled: bool = True, max_leverage: float = 2.0, annual_rate_pct: float = 8.35) -> dict[str, Any]:
        r = self._client.post(
            "/api/v1/account/margin/config",
            json={"enabled": enabled, "max_leverage": max_leverage, "annual_rate_pct": annual_rate_pct},
        )
        r.raise_for_status()
        return r.json()

    def repay_margin_debt(self, amount: float) -> dict[str, Any]:
        r = self._client.post("/api/v1/account/margin/repay", json={"amount": amount})
        r.raise_for_status()
        return r.json()

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        r = self._client.delete(f"/api/v1/orders/{order_id}", params={"source": self.source})
        r.raise_for_status()
        return r.json()

    def create_conditional_order(
        self,
        symbol: str,
        side: str,
        trigger_op: str,
        trigger_price: float,
        quantity: int,
        order_type: str = "BEST_5_IOC",
        limit_price: Optional[float] = None,
        note: str = "",
    ) -> dict[str, Any]:
        """创建价格条件单（止盈/止损/突破触发）。"""
        r = self._client.post(
            "/api/v1/algo/conditional",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "trigger_op": trigger_op.upper(),
                "trigger_price": trigger_price,
                "quantity": quantity,
                "order_type": order_type.upper(),
                "limit_price": limit_price,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def create_twap_order(
        self,
        symbol: str,
        side: str,
        total_quantity: int,
        slices: int = 5,
        interval_sec: float = 3.0,
        order_type: str = "BEST_5_IOC",
        limit_price: Optional[float] = None,
        note: str = "",
    ) -> dict[str, Any]:
        """创建机构级 TWAP 智能拆单任务。"""
        r = self._client.post(
            "/api/v1/algo/twap",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "total_quantity": total_quantity,
                "slices": slices,
                "interval_sec": interval_sec,
                "order_type": order_type.upper(),
                "limit_price": limit_price,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def sim_control(self, **kwargs: Any) -> dict[str, Any]:
        r = self._client.post("/api/v1/sim/control", json=kwargs)
        r.raise_for_status()
        return r.json()

    def get_market_breadth(self, limit: int = 16) -> dict[str, Any]:
        """获取全市场 A 股实时涨停池（连板天梯）与跌停情绪广度数据。"""
        r = self._client.get("/api/v1/market/breadth", params={"limit": limit})
        r.raise_for_status()
        return r.json()

    def get_capital_flow(self, symbol: str, days: int = 10) -> dict[str, Any]:
        """获取个股真实主力资金流向（超大单/大单/中单/小单净流入与近N日主力趋势）。"""
        r = self._client.get(f"/api/v1/market/capital-flow/{symbol}", params={"days": days})
        r.raise_for_status()
        return r.json()

    def get_margin_and_lhb(self, symbol: str) -> dict[str, Any]:
        """获取个股真实融资融券余额及龙虎榜前五买卖营业部/机构席位。"""
        r = self._client.get(f"/api/v1/market/lhb-margin/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_microstructure(self, symbol: str) -> dict[str, Any]:
        """获取机构级微观结构指标（OBI、Microprice、VPIN、Kyle's Lambda 与多档资金扫盘冲击曲线）。"""
        r = self._client.get(f"/api/v1/market/microstructure/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_account_tca(self) -> dict[str, Any]:
        """获取账户成交后交易成本归因分析（TCA）。"""
        r = self._client.get("/api/v1/account/tca")
        r.raise_for_status()
        return r.json()

    def get_trading_journal(self) -> dict[str, Any]:
        """获取账户 FIFO 闭环交易复盘日志（盈亏比/期望值/连胜连亏/分标的归因）。"""
        r = self._client.get("/api/v1/account/journal")
        r.raise_for_status()
        return r.json()

    def create_sniper_order(
        self,
        symbol: str,
        side: str,
        total_quantity: int,
        limit_price: float,
        max_slice_lots: int = 30,
        min_sweep_lots: int = 1,
        timeout_sec: float = 300.0,
        note: str = "",
    ) -> dict[str, Any]:
        """创建机构级隐身流动性狙击单 (SNIPER)。"""
        r = self._client.post(
            "/api/v1/algo/sniper",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "total_quantity": total_quantity,
                "limit_price": limit_price,
                "max_slice_lots": max_slice_lots,
                "min_sweep_lots": min_sweep_lots,
                "timeout_sec": timeout_sec,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_margin_account(self) -> dict[str, Any]:
        """获取两融信用账户状态与维持担保比例。"""
        r = self._client.get("/api/v1/account/margin")
        r.raise_for_status()
        return r.json()

    def configure_margin(self, enabled: bool = True, max_leverage: float = 2.0, annual_rate_pct: float = 8.35) -> dict[str, Any]:
        """开启/配置两融杠杆参数。"""
        r = self._client.post(
            "/api/v1/account/margin/config",
            json={"enabled": enabled, "max_leverage": max_leverage, "annual_rate_pct": annual_rate_pct},
        )
        r.raise_for_status()
        return r.json()

    def repay_margin_debt(self, amount: float) -> dict[str, Any]:
        """偿还两融负债（先息后本）。"""
        r = self._client.post("/api/v1/account/margin/repay", json={"amount": amount})
        r.raise_for_status()
        return r.json()

    def get_sector_flows(self, board_type: str = "INDUSTRY", limit: int = 15) -> dict[str, Any]:
        """获取全市场 A 股行业/概念板块主力资金净流入与净流出排行。"""
        r = self._client.get("/api/v1/market/sector-flows", params={"board_type": board_type.upper(), "limit": limit})
        r.raise_for_status()
        return r.json()

    def get_abnormal_monitor(self, symbol: str) -> dict[str, Any]:
        """获取 A 股交易所异动/严重异动监管红线偏离度与次日触发价。"""
        r = self._client.get(f"/api/v1/market/abnormal-monitor/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_quant_factors(self, symbol: str) -> dict[str, Any]:
        """获取个股 18+ 项实时+历史多维量化因子与综合 Alpha 评分。"""
        r = self._client.get(f"/api/v1/market/factors/{symbol}")
        r.raise_for_status()
        return r.json()

    def analyze_pairs_spread(
        self,
        symbol_a: str,
        symbol_b: str,
        lookback_days: int = 60,
        entry_z: float = 2.0,
    ) -> dict[str, Any]:
        """统计套利配对价差分析（OLS 对冲比 β / OU 半衰期 / 实时 Z-Score 信号）。"""
        r = self._client.post(
            "/api/v1/market/pairs/analyze",
            json={"symbol_a": symbol_a, "symbol_b": symbol_b, "lookback_days": lookback_days, "entry_z": entry_z},
        )
        r.raise_for_status()
        return r.json()

    def list_sub_accounts(self, leaderboard: bool = False) -> dict[str, Any]:
        """获取多账户子组合列表或收益排行榜。"""
        path = "/api/v1/accounts/leaderboard" if leaderboard else "/api/v1/accounts"
        r = self._client.get(path)
        r.raise_for_status()
        return r.json()

    def create_sub_account(
        self,
        account_id: str,
        label: str = "",
        initial_cash: float = 1_000_000.0,
        t_plus_1_enabled: bool = True,
        margin_enabled: bool = False,
    ) -> dict[str, Any]:
        """创建隔离的多账户子组合。"""
        r = self._client.post(
            "/api/v1/accounts",
            json={
                "account_id": account_id,
                "label": label,
                "initial_cash": initial_cash,
                "t_plus_1_enabled": t_plus_1_enabled,
                "margin_enabled": margin_enabled,
            },
        )
        r.raise_for_status()
        return r.json()

    def activate_sub_account(self, account_id: str) -> dict[str, Any]:
        """切换当前活跃子账户。"""
        r = self._client.post(f"/api/v1/accounts/{account_id}/activate")
        r.raise_for_status()
        return r.json()

    def get_correlation_matrix(self, symbols: Optional[list[str]] = None, lookback_days: int = 60) -> dict[str, Any]:
        """计算多只 A 股截面相关性矩阵、波动率、Beta 与夏普。"""
        r = self._client.post(
            "/api/v1/market/correlation-matrix",
            json={"symbols": symbols or [], "lookback_days": lookback_days},
        )
        r.raise_for_status()
        return r.json()

    def rebalance_portfolio(
        self,
        weighting_mode: str = "INVERSE_VOL",
        symbols: Optional[list[str]] = None,
        target_weights: Optional[dict[str, float]] = None,
        cash_reserve_pct: float = 5.0,
        liquidate_unlisted: bool = False,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """执行或预演机构级目标权重组合再平衡（EQUAL_WEIGHT / INVERSE_VOL / ALPHA_SCORE / CUSTOM）。"""
        r = self._client.post(
            "/api/v1/portfolio/rebalance",
            json={
                "weighting_mode": weighting_mode.upper(),
                "symbols": symbols or [],
                "target_weights": target_weights or {},
                "cash_reserve_pct": cash_reserve_pct,
                "liquidate_unlisted": liquidate_unlisted,
                "dry_run": dry_run,
                "source": self.source,
            },
        )
        r.raise_for_status()
        return r.json()

    def run_portfolio_stress_test(self, shock_pcts: Optional[list[float]] = None) -> dict[str, Any]:
        """运行账户持仓 VaR/CVaR、沪深300 Beta、L2 清仓滑点与股灾情景压力测试。"""
        r = self._client.post("/api/v1/account/risk/stress-test", json={"shock_pcts": shock_pcts})
        r.raise_for_status()
        return r.json()

    def check_margin_liquidation(
        self,
        threshold_pct: float = 130.0,
        target_ratio_pct: float = 150.0,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """核查并预演/执行两融维持担保比例强平线强制平仓。"""
        r = self._client.post(
            "/api/v1/account/margin/check-liquidation",
            json={"threshold_pct": threshold_pct, "target_ratio_pct": target_ratio_pct, "dry_run": dry_run},
        )
        r.raise_for_status()
        return r.json()

    def get_arena_history(self) -> dict[str, Any]:
        """获取 AI 竞技场各策略历史净值曲线。"""
        r = self._client.get("/api/v1/arena/history")
        r.raise_for_status()
        return r.json()

    def get_arena_status(self) -> dict[str, Any]:
        """模拟竞技场的当前排名。"""
        r = self._client.get("/api/v1/arena/status")
        r.raise_for_status()
        return r.json()

    def arena_toggle(self, bot_id: str, enabled: bool, symbol: Optional[str] = None) -> dict[str, Any]:
        """明确启用或暂停参赛席位。all 仅指六个内置策略。"""
        body = {"bot_id": bot_id, "enabled": enabled, "model_id": self.model_id}
        if symbol is not None:
            body["symbol"] = symbol
        r = self._client.post("/api/v1/arena/toggle", json=body)
        r.raise_for_status()
        return r.json()

    def arena_config(self, bot_id: str, *, aggressiveness: Optional[float] = None,
                     max_position_pct: Optional[float] = None, focus_symbol: Optional[str] = None) -> dict[str, Any]:
        body = {"bot_id": bot_id, "aggressiveness": aggressiveness, "max_position_pct": max_position_pct,
                "focus_symbol": focus_symbol}
        r = self._client.post("/api/v1/arena/config", json={k: v for k, v in body.items() if v is not None})
        r.raise_for_status()
        return r.json()

    def arena_step(self) -> dict[str, Any]:
        """仅触发已启用策略的决策，不改变模拟时钟。"""
        r = self._client.post("/api/v1/arena/step", json={})
        r.raise_for_status()
        return r.json()

    def arena_reset(self, bot_id: str) -> dict[str, Any]:
        """重置指定席位的模拟资金与持仓。"""
        r = self._client.post("/api/v1/arena/reset", params={"bot_id": bot_id})
        r.raise_for_status()
        return r.json()

    def model_account(self) -> dict[str, Any]:
        """仅返回外部模型的独立模拟账户。"""
        return self.execute_tool("get_account", {})["result"]

    def model_preview(self, symbol: str, side: str, quantity: int, price: Optional[float] = None,
                      order_type: str = "LIMIT") -> dict[str, Any]:
        args = {"symbol": symbol, "side": side, "quantity": quantity, "order_type": order_type}
        if price is not None:
            args["price"] = price
        return self.execute_tool("preview_order_liquidity", args)["result"]

    def model_order(self, symbol: str, side: str, quantity: int, *, epoch: int, client_order_id: str,
                    price: Optional[float] = None, order_type: str = "LIMIT") -> dict[str, Any]:
        """只提交模型席位的模拟委托。重试时复用原轮次和请求标识。"""
        args = {"symbol": symbol, "side": side, "quantity": quantity, "order_type": order_type,
                "epoch": epoch, "client_order_id": client_order_id}
        if price is not None:
            args["price"] = price
        return self.execute_tool("place_order", args)["result"]

    def model_cancel(self, order_id: int, *, epoch: int, client_order_id: str) -> dict[str, Any]:
        return self.execute_tool("cancel_order", {"order_id": order_id, "epoch": epoch,
                                                   "client_order_id": client_order_id})["result"]

    def screen_market(self, **filters: Any) -> dict[str, Any]:
        """执行机构级多因子实时条件选股器。"""
        r = self._client.post("/api/v1/market/screener", json=filters)
        r.raise_for_status()
        return r.json()

    def place_basket_order(
        self,
        legs: list[dict[str, Any]],
        dry_run: bool = False,
        atomic_precheck: bool = False,
        client_basket_id: Optional[str] = None,
        reason: str = "",
    ) -> dict[str, Any]:
        """执行或预演多标的一篮子组合委托。"""
        r = self._client.post(
            "/api/v1/orders/basket",
            json={
                "legs": legs,
                "dry_run": dry_run,
                "atomic_precheck": atomic_precheck,
                "client_basket_id": client_basket_id,
                "source": self.source,
                "reason": reason,
            },
        )
        r.raise_for_status()
        return r.json()

    def replace_order(self, order_id: str, new_price: float, new_quantity: Optional[int] = None) -> dict[str, Any]:
        """原子撤单改价重报。"""
        r = self._client.post(
            f"/api/v1/orders/{order_id}/replace",
            json={"new_price": new_price, "new_quantity": new_quantity, "source": self.source},
        )
        r.raise_for_status()
        return r.json()

    def create_pov_order(
        self,
        symbol: str,
        side: str,
        total_quantity: int,
        participation_rate_pct: float = 15.0,
        max_slice_lots: int = 50,
        order_type: str = "BEST_5_IOC",
        limit_price: Optional[float] = None,
        note: str = "",
    ) -> dict[str, Any]:
        """创建机构级 POV 按市场新增成交量占比跟单算法。"""
        r = self._client.post(
            "/api/v1/algo/pov",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "total_quantity": total_quantity,
                "participation_rate_pct": participation_rate_pct,
                "max_slice_lots": max_slice_lots,
                "order_type": order_type.upper(),
                "limit_price": limit_price,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def create_trailing_stop_order(
        self,
        symbol: str,
        quantity: int,
        trail_pct: float = 2.0,
        side: str = "SELL",
        activation_price: Optional[float] = None,
        note: str = "",
    ) -> dict[str, Any]:
        """创建移动追踪止损/止盈单。"""
        r = self._client.post(
            "/api/v1/algo/trailing-stop",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "quantity": quantity,
                "trail_pct": trail_pct,
                "activation_price": activation_price,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def create_vwap_order(
        self,
        symbol: str,
        side: str,
        total_quantity: int,
        slices: int = 6,
        interval_sec: float = 3.0,
        profile: str = "ASHARE_U",
        note: str = "",
    ) -> dict[str, Any]:
        """创建机构级 VWAP 成交量剖面拆单。"""
        r = self._client.post(
            "/api/v1/algo/vwap",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "total_quantity": total_quantity,
                "slices": slices,
                "interval_sec": interval_sec,
                "profile": profile.upper(),
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def run_backtest(
        self,
        symbol: str,
        strategy: str = "MA_CROSS",
        period: str = "1d",
        initial_cash: float = 1_000_000.0,
        slippage_bps: float = 5.0,
        params: Optional[dict[str, float]] = None,
        stop_loss_pct: Optional[float] = None,
        take_profit_pct: Optional[float] = None,
        volume_impact_enabled: bool = False,
        max_bar_participation_pct: float = 15.0,
    ) -> dict[str, Any]:
        """基于真实历史 A 股 K 线运行量化策略回测（支持6大策略/止盈止损/量能冲击滑点/Sortino/Calmar）。"""
        r = self._client.post(
            "/api/v1/backtest/run",
            json={
                "symbol": symbol,
                "strategy": strategy,
                "period": period,
                "initial_cash": initial_cash,
                "slippage_bps": slippage_bps,
                "params": params or {},
                "stop_loss_pct": stop_loss_pct,
                "take_profit_pct": take_profit_pct,
                "volume_impact_enabled": volume_impact_enabled,
                "max_bar_participation_pct": max_bar_participation_pct,
            },
        )
        r.raise_for_status()
        return r.json()

    def optimize_backtest(
        self,
        symbol: str,
        strategy: str = "MA_CROSS",
        period: str = "1d",
        metric: str = "sharpe_ratio",
        param_grid: Optional[dict[str, list[float]]] = None,
    ) -> dict[str, Any]:
        """执行策略参数网格寻优并返回最优组合排名。"""
        r = self._client.post(
            "/api/v1/backtest/optimize",
            json={
                "symbol": symbol,
                "strategy": strategy,
                "period": period,
                "metric": metric,
                "param_grid": param_grid or {},
            },
        )
        r.raise_for_status()
        return r.json()

    def run_portfolio_backtest(
        self,
        symbols: list[str],
        strategy: str = "MA_CROSS",
        period: str = "1d",
        weights: Optional[list[float]] = None,
        initial_cash: float = 1_000_000.0,
    ) -> dict[str, Any]:
        """执行多标的 A 股组合历史回测（同步交易日对齐 + 两两相关性矩阵）。"""
        r = self._client.post(
            "/api/v1/backtest/portfolio",
            json={
                "symbols": symbols,
                "weights": weights,
                "strategy": strategy,
                "period": period,
                "initial_cash": initial_cash,
            },
        )
        r.raise_for_status()
        return r.json()

    def sim_step(self, symbol: str, steps: int = 5) -> dict[str, Any]:
        """同步推进仿真撮合 N 步，并返回最新观测（适合 RL / LLM 同步评测）。"""
        return self.execute_tool("sim_step", {"symbol": symbol, "steps": steps})["result"]

    def get_system_metrics(self) -> dict[str, Any]:
        """获取撮合引擎实时运行遥测指标与缓存统计。"""
        r = self._client.get("/api/v1/metrics")
        r.raise_for_status()
        return r.json()

    def get_audit_events(
        self,
        event_type: Optional[str] = None,
        symbol: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """获取结构化交易执行与风控审计日志。"""
        params: dict[str, Any] = {"limit": limit}
        if event_type:
            params["event_type"] = event_type
        if symbol:
            params["symbol"] = symbol
        r = self._client.get("/api/v1/audit/events", params=params)
        r.raise_for_status()
        return r.json()["events"]

    def register_webhook(
        self,
        url: str,
        events: Optional[list[str]] = None,
        secret: Optional[str] = None,
        note: str = "",
    ) -> dict[str, Any]:
        """注册异步事件 Webhook（支持 HMAC-SHA256 签名）。"""
        r = self._client.post(
            "/api/v1/webhooks",
            json={"url": url, "events": events or ["*"], "secret": secret, "note": note},
        )
        r.raise_for_status()
        return r.json()

    def start_recording(self, symbols: Optional[list[str]] = None, max_frames: int = 2000, note: str = "") -> dict[str, Any]:
        """开启十档 L2 盘口与逐笔录制。"""
        r = self._client.post(
            "/api/v1/replay/record/start",
            json={"symbols": symbols or [], "max_frames": max_frames, "note": note},
        )
        r.raise_for_status()
        return r.json()

    def stop_recording(self) -> dict[str, Any]:
        """停止录制并落盘归档。"""
        r = self._client.post("/api/v1/replay/record/stop")
        r.raise_for_status()
        return r.json()

    def list_replay_sessions(self) -> list[dict[str, Any]]:
        """列出所有 L2 录制回放会话。"""
        r = self._client.get("/api/v1/replay/sessions")
        r.raise_for_status()
        return r.json()["sessions"]

    def step_replay(self, session_id: str, steps: int = 1, reset: bool = False) -> dict[str, Any]:
        """确定性按帧回放 L2 录制数据至撮合引擎。"""
        r = self._client.post(
            f"/api/v1/replay/sessions/{session_id}/step",
            json={"steps": steps, "reset": reset},
        )
        r.raise_for_status()
        return r.json()

    def next_trading_day(self) -> dict[str, Any]:
        """切换下一交易日（解锁 T+1 当日买入持仓）。"""
        r = self._client.post("/api/v1/account/next-day")
        r.raise_for_status()
        return r.json()

    def get_chip_profile(self, symbol: str, bins: int = 40) -> dict[str, Any]:
        """获取 A 股换手率衰减移动筹码分布（CYQ）。"""
        r = self._client.get(f"/api/v1/market/chip-profile/{symbol}", params={"bins": bins})
        r.raise_for_status()
        return r.json()

    def create_alert(
        self,
        symbol: str,
        metric: str,
        threshold: float,
        one_shot: bool = True,
        cooldown_sec: float = 60.0,
        note: str = "",
    ) -> dict[str, Any]:
        """创建服务端实时价格/盘口微结构预警规则。"""
        r = self._client.post(
            "/api/v1/alerts",
            json={
                "symbol": symbol,
                "metric": metric.upper(),
                "threshold": threshold,
                "one_shot": one_shot,
                "cooldown_sec": cooldown_sec,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def list_alerts(self, symbol: Optional[str] = None, active_only: bool = False) -> list[dict[str, Any]]:
        """列出服务端预警规则。"""
        params: dict[str, Any] = {"active_only": active_only}
        if symbol:
            params["symbol"] = symbol
        r = self._client.get("/api/v1/alerts", params=params)
        r.raise_for_status()
        return r.json()["alerts"]

    def delete_alert(self, alert_id: str) -> dict[str, Any]:
        """删除指定服务端预警规则。"""
        r = self._client.delete(f"/api/v1/alerts/{alert_id}")
        r.raise_for_status()
        return r.json()

    def run_walk_forward(
        self,
        symbol: str,
        strategy: str = "MA_CROSS",
        folds: int = 3,
        metric: str = "sharpe_ratio",
        period: str = "1d",
        param_grid: Optional[dict[str, list[float]]] = None,
    ) -> dict[str, Any]:
        """运行 Walk-Forward 滚动样本外验证并测算过拟合衰减比 (WFE)。"""
        r = self._client.post(
            "/api/v1/backtest/walk-forward",
            json={
                "symbol": symbol,
                "strategy": strategy.upper(),
                "folds": folds,
                "metric": metric,
                "period": period,
                "param_grid": param_grid or {},
            },
        )
        r.raise_for_status()
        return r.json()

    def run_monte_carlo(
        self,
        symbol: str,
        strategy: str = "MA_CROSS",
        simulations: int = 500,
        ruin_threshold_pct: float = 20.0,
        period: str = "1d",
        seed: Optional[int] = None,
    ) -> dict[str, Any]:
        """运行蒙特卡洛 Bootstrap 交易序列重抽样风控模拟。"""
        r = self._client.post(
            "/api/v1/backtest/monte-carlo",
            json={
                "symbol": symbol,
                "strategy": strategy.upper(),
                "simulations": simulations,
                "ruin_threshold_pct": ruin_threshold_pct,
                "period": period,
                "seed": seed,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_compliance_report(self) -> dict[str, Any]:
        """获取税费对账与程序化合规监管报告。"""
        r = self._client.get("/api/v1/account/compliance-report")
        r.raise_for_status()
        return r.json()

    def get_corporate_calendar(self, symbol: str) -> dict[str, Any]:
        """获取上市公司财报披露与分红除权日历。"""
        r = self._client.get(f"/api/v1/market/calendar/{symbol}")
        r.raise_for_status()
        return r.json()

    def export_fills_csv(self) -> str:
        """下载 UTF-8-BOM 成交明细 CSV 文本。"""
        r = self._client.get("/api/v1/account/export/fills.csv")
        r.raise_for_status()
        return r.text

    def export_journal_csv(self) -> str:
        """下载 UTF-8-BOM FIFO 闭环交易复盘 CSV 文本。"""
        r = self._client.get("/api/v1/account/export/journal.csv")
        r.raise_for_status()
        return r.text

    def create_grid_order(
        self,
        symbol: str,
        lower_price: float,
        upper_price: float,
        grid_levels: int = 6,
        shares_per_grid: int = 200,
        max_total_trades: int = 20,
        note: str = "",
    ) -> dict[str, Any]:
        """创建 A 股自动化量化网格交易策略。"""
        r = self._client.post(
            "/api/v1/algo/grid",
            json={
                "symbol": symbol,
                "lower_price": lower_price,
                "upper_price": upper_price,
                "grid_levels": grid_levels,
                "shares_per_grid": shares_per_grid,
                "max_total_trades": max_total_trades,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def create_pairs_trigger(
        self,
        symbol_a: str,
        symbol_b: str,
        trigger_ratio_op: str,
        trigger_ratio: float,
        action_on_trigger: str = "BUY_A_SELL_B",
        qty_a: int = 0,
        qty_b: int = 0,
        note: str = "",
    ) -> dict[str, Any]:
        """创建统计套利配对价差自动触发任务。"""
        r = self._client.post(
            "/api/v1/algo/pairs",
            json={
                "symbol_a": symbol_a,
                "symbol_b": symbol_b,
                "trigger_ratio_op": trigger_ratio_op.upper(),
                "trigger_ratio": trigger_ratio,
                "action_on_trigger": action_on_trigger.upper(),
                "qty_a": qty_a,
                "qty_b": qty_b,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_orderflow_footprint(self, symbol: str, limit: int = 200) -> dict[str, Any]:
        """获取日内订单流足迹图 (POC / VAH / VAL / CVD 背离)。"""
        r = self._client.get(f"/api/v1/market/footprint/{symbol}", params={"limit": limit})
        r.raise_for_status()
        return r.json()

    def get_mtf_confluence(self, symbol: str) -> dict[str, Any]:
        """获取 5m/15m/60m/1d 四周期技术共振扫描结果。"""
        r = self._client.get(f"/api/v1/market/mtf-confluence/{symbol}")
        r.raise_for_status()
        return r.json()

    def simulate_execution_schedule(
        self,
        symbol: str,
        quantity: int,
        side: str = "BUY",
        horizon_minutes: float = 30.0,
        slices: int = 10,
        urgency: str = "BALANCED",
    ) -> dict[str, Any]:
        """运行 Almgren-Chriss 事前最优拆单与执行落差对比模拟器。"""
        r = self._client.post(
            "/api/v1/algo/simulate-schedule",
            json={
                "symbol": symbol,
                "side": side.upper(),
                "quantity": quantity,
                "horizon_minutes": horizon_minutes,
                "slices": slices,
                "urgency": urgency.upper(),
            },
        )
        r.raise_for_status()
        return r.json()

    def get_llm_tools(self) -> list[dict[str, Any]]:
        """获取标准 OpenAI / Gemini Function Calling Tool Schema。"""
        r = self._client.get("/api/v1/agent/tools", params={"model_id": self.model_id})
        r.raise_for_status()
        return r.json()["tools"]

    def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """统一执行 LLM 返回的 tool_call。"""
        r = self._client.post(
            "/api/v1/agent/execute",
            json={"tool_name": tool_name, "arguments": arguments, "model_id": self.model_id},
        )
        r.raise_for_status()
        return r.json()

    def optimize_portfolio(
        self,
        symbols: Optional[list[str]] = None,
        objective: str = "RISK_PARITY",
        lookback_days: int = 90,
        max_weight_pct: float = 50.0,
        min_weight_pct: float = 0.0,
    ) -> dict[str, Any]:
        """运行 Markowitz / Ledoit-Wolf / 风险平价 (ERC) / 最大分散化组合优化器。"""
        r = self._client.post(
            "/api/v1/portfolio/optimize",
            json={
                "symbols": symbols or [],
                "objective": objective.upper(),
                "lookback_days": lookback_days,
                "max_weight_pct": max_weight_pct,
                "min_weight_pct": min_weight_pct,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_rrg_rotation(
        self,
        symbols: Optional[list[str]] = None,
        benchmark: str = "sh000300",
        lookback_days: int = 80,
        tail_length: int = 6,
    ) -> dict[str, Any]:
        """获取 RRG 相对轮动图四象限轨迹（领涨/转弱/滞后/改善）。"""
        r = self._client.post(
            "/api/v1/market/rrg",
            json={
                "symbols": symbols or [],
                "benchmark": benchmark,
                "lookback_days": lookback_days,
                "tail_length": tail_length,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_alpha_leaderboard(
        self,
        symbols: Optional[list[str]] = None,
        preset: str = "BALANCED_ALPHA",
        factor_weights: Optional[dict[str, float]] = None,
        top_k: int = 3,
    ) -> dict[str, Any]:
        """获取横截面多因子 Alpha 综合评分排行榜与 Top-K 调仓权重。"""
        r = self._client.post(
            "/api/v1/market/alpha-rank",
            json={
                "symbols": symbols or [],
                "preset": preset.upper(),
                "factor_weights": factor_weights or {},
                "top_k": top_k,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_short_positions(self) -> dict[str, Any]:
        """查询融券空头负债持仓、融券冻结资金与实时浮盈亏。"""
        r = self._client.get("/api/v1/margin/shorts")
        r.raise_for_status()
        return r.json()

    def short_sell(
        self,
        symbol: str,
        quantity: int,
        price: Optional[float] = None,
        uptick_guard: bool = True,
        reason: str = "",
    ) -> dict[str, Any]:
        """执行 A 股融券卖出做空（支持提价规则校验与融券资金锁定）。"""
        r = self._client.post(
            "/api/v1/margin/short-sell",
            json={
                "symbol": symbol,
                "quantity": quantity,
                "price": price,
                "uptick_guard": uptick_guard,
                "source": self.source,
                "reason": reason,
            },
        )
        r.raise_for_status()
        return r.json()

    def buy_to_cover(
        self,
        symbol: str,
        quantity: int,
        price: Optional[float] = None,
        reason: str = "",
    ) -> dict[str, Any]:
        """执行 A 股买券还券平空仓。"""
        r = self._client.post(
            "/api/v1/margin/buy-to-cover",
            json={
                "symbol": symbol,
                "quantity": quantity,
                "price": price,
                "source": self.source,
                "reason": reason,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_stock_volume_profile(self, symbol: str, refresh: bool = False) -> dict[str, Any]:
        """获取单只股票专属真实逐笔成交频率、手数分位数与 20日量能画像。"""
        r = self._client.get(f"/api/v1/market/volume-profile/{symbol}", params={"refresh": refresh})
        r.raise_for_status()
        return r.json()

    def get_market_attention(self, symbol: str) -> dict[str, Any]:
        """获取个股实时市场曝光度、散户入场率倍率与 FOMO/恐慌情绪。"""
        r = self._client.get(f"/api/v1/market/attention/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_ths_hot_rank(self, limit: int = 50) -> dict[str, Any]:
        """获取同花顺实时人气热榜 Top 100。"""
        r = self._client.get("/api/v1/market/hot-rank", params={"limit": limit})
        r.raise_for_status()
        return r.json()

    def get_sector_contagion(self) -> dict[str, Any]:
        """获取实时板块/概念龙头共振与跟风曝光溢出雷达。"""
        r = self._client.get("/api/v1/market/sector-contagion")
        r.raise_for_status()
        return r.json()

    def get_sim_lhb(self, symbol: str) -> dict[str, Any]:
        """获取个股今日实时仿真龙虎榜买卖前五席位及我方排名。"""
        r = self._client.get(f"/api/v1/market/sim-lhb/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_market_regime(self, symbol: str) -> dict[str, Any]:
        """获取个股量化市场状态（Hurst / ADX / 效率比 / 波动率挤压与推荐策略）。"""
        r = self._client.get(f"/api/v1/market/regime/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_chart_patterns(self, symbol: str) -> dict[str, Any]:
        """扫描个股经典 A 股 K 线与量价结构形态。"""
        r = self._client.get(f"/api/v1/market/patterns/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_shortline_radar(
        self,
        symbol: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """获取同花顺级全市场实时短线精灵异动流。"""
        params: dict[str, Any] = {"limit": limit}
        if symbol:
            params["symbol"] = symbol
        if event_type:
            params["event_type"] = event_type
        r = self._client.get("/api/v1/market/shortline-radar", params=params)
        r.raise_for_status()
        return r.json()

    def get_emotion_cycle(self) -> dict[str, Any]:
        """获取 A 股短线情绪周期五阶段温度计与仓位上限指引。"""
        r = self._client.get("/api/v1/market/emotion-cycle")
        r.raise_for_status()
        return r.json()

    def get_portfolio_attribution(self) -> dict[str, Any]:
        """获取机构级组合行业/市值/板块敞口与流动性变现天数归因诊断。"""
        r = self._client.get("/api/v1/account/portfolio-attribution")
        r.raise_for_status()
        return r.json()

    def hydrate_hot_stocks(
        self,
        limit: int = 5,
        cap_tiers: Optional[list[str]] = None,
        add_to_watchlist: bool = True,
    ) -> dict[str, Any]:
        """从同花顺实时人气热榜批量装载热门中小盘标的的真实逐笔量能 DNA。"""
        r = self._client.post(
            "/api/v1/market/hydrate-hot-stocks",
            json={
                "limit": limit,
                "cap_tiers": cap_tiers if cap_tiers is not None else ["MICRO", "SMALL", "MID"],
                "add_to_watchlist": add_to_watchlist,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_impact_matrix(
        self,
        symbols: Optional[list[str]] = None,
        order_rmb: float = 1_000_000.0,
        hydrate_real_volume: bool = True,
    ) -> dict[str, Any]:
        """跨盘股真实量能冲击对比实验室（统一金额扫盘滑点/砸空状态/真实逐笔频次横向对照）。"""
        r = self._client.post(
            "/api/v1/market/impact-matrix",
            json={
                "symbols": symbols or [],
                "order_rmb": order_rmb,
                "hydrate_real_volume": hydrate_real_volume,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_circuit_breaker(self) -> dict[str, Any]:
        """查询账户硬熔断器与 Kill-Switch 实时状态。"""
        r = self._client.get("/api/v1/account/circuit-breaker")
        r.raise_for_status()
        return r.json()

    def configure_circuit_breaker(
        self,
        enabled: Optional[bool] = None,
        max_drawdown_pct: Optional[float] = None,
        max_daily_loss_pct: Optional[float] = None,
        max_orders_per_minute: Optional[int] = None,
        kill_switch_active: Optional[bool] = None,
        reset_trip: bool = False,
    ) -> dict[str, Any]:
        """配置或触发/重置账户级硬熔断护栏与全局紧急停止 Kill-Switch。"""
        payload: dict[str, Any] = {"reset_trip": reset_trip}
        if enabled is not None:
            payload["enabled"] = enabled
        if max_drawdown_pct is not None:
            payload["max_drawdown_pct"] = max_drawdown_pct
        if max_daily_loss_pct is not None:
            payload["max_daily_loss_pct"] = max_daily_loss_pct
        if max_orders_per_minute is not None:
            payload["max_orders_per_minute"] = max_orders_per_minute
        if kill_switch_active is not None:
            payload["kill_switch_active"] = kill_switch_active
        r = self._client.post("/api/v1/account/circuit-breaker", json=payload)
        r.raise_for_status()
        return r.json()

    def get_sim_capital_flow(self, symbol: str) -> dict[str, Any]:
        """获取仿真盘个股实时日内四层资金流向（超大单/大单/中单/小单净流入与博弈曲线）。"""
        r = self._client.get(f"/api/v1/market/sim-capital-flow/{symbol}")
        r.raise_for_status()
        return r.json()

    def create_board_sniper(
        self,
        symbol: str,
        quantity: int,
        mode: str = "SWEEP_BOARD",
        trigger_pct_of_limit: float = 98.8,
        max_ask_lots_to_fire: int = 800,
        min_attention_score: float = 0.0,
        note: str = "",
    ) -> dict[str, Any]:
        """创建 A 股打板扫板 / 炸板二次回封狙击算法任务 (BOARD_SNIPER)。"""
        r = self._client.post(
            "/api/v1/algo/board-sniper",
            json={
                "symbol": symbol,
                "mode": mode.upper(),
                "quantity": quantity,
                "trigger_pct_of_limit": trigger_pct_of_limit,
                "max_ask_lots_to_fire": max_ask_lots_to_fire,
                "min_attention_score": min_attention_score,
                "source": self.source,
                "note": note,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_key_levels(self, symbol: str) -> dict[str, Any]:
        """获取个股实时关键阻力支撑、分时 VWAP ±1σ/±2σ 偏离带与盈亏比。"""
        r = self._client.get(f"/api/v1/market/key-levels/{symbol}")
        r.raise_for_status()
        return r.json()

    def inject_catalyst(
        self,
        symbol: str,
        catalyst_type: str = "POLICY_TAILWIND",
        intensity: float = 1.0,
        headline: str = "",
        propagate_to_sector: bool = True,
    ) -> dict[str, Any]:
        """向仿真盘注入突发利好/利空公告催化剂并向同板块传导共振。"""
        r = self._client.post(
            "/api/v1/sim/catalyst",
            json={
                "symbol": symbol,
                "catalyst_type": catalyst_type.upper(),
                "intensity": intensity,
                "headline": headline,
                "propagate_to_sector": propagate_to_sector,
            },
        )
        r.raise_for_status()
        return r.json()

    def calibrate_sim_from_live(
        self,
        symbols: Optional[list[str]] = None,
        include_hot_top_n: int = 6,
        sync_prices: bool = False,
        refresh_profiles: bool = True,
    ) -> dict[str, Any]:
        """实时抄盘采集正在运行的实盘五档深度/价差/逐笔频率与热榜，无损标定更新拟真盘。"""
        r = self._client.post(
            "/api/v1/sim/calibrate-from-live",
            json={
                "symbols": symbols or [],
                "include_hot_top_n": include_hot_top_n,
                "sync_prices": sync_prices,
                "refresh_profiles": refresh_profiles,
            },
        )
        r.raise_for_status()
        return r.json()

    def get_live_calibration_report(self, symbols: Optional[list[str]] = None) -> dict[str, Any]:
        """获取当前拟真盘 vs 实盘的五档深度、价差与成交频率标定拟合报告。"""
        params = {"symbols": ",".join(symbols)} if symbols else None
        r = self._client.get("/api/v1/sim/calibration-report", params=params)
        r.raise_for_status()
        return r.json()

    def start_live_recording(
        self,
        symbols: Optional[list[str]] = None,
        max_frames: int = 600,
        note: str = "",
    ) -> dict[str, Any]:
        """直录正在运行的真实 A 股实盘五档盘口与逐笔流为可回放 JSONL 会话。"""
        r = self._client.post(
            "/api/v1/live/record/start",
            json={"symbols": symbols or [], "max_frames": max_frames, "note": note, "source_mode": "LIVE"},
        )
        r.raise_for_status()
        return r.json()

    def stop_live_recording(self) -> dict[str, Any]:
        """停止实盘五档录盘并返回可回放会话摘要。"""
        r = self._client.post("/api/v1/live/record/stop")
        r.raise_for_status()
        return r.json()

    def get_live_market_wind(self) -> dict[str, Any]:
        """获取当前实盘大盘指数、涨跌停情绪宽度与行业风口同步状态。"""
        r = self._client.get("/api/v1/market/live-wind")
        r.raise_for_status()
        return r.json()

    def sync_live_market_wind(
        self,
        mirror_live_wind: Optional[bool] = None,
        live_shadow_enabled: Optional[bool] = None,
        shadow_strength: Optional[float] = None,
        refresh_now: bool = True,
    ) -> dict[str, Any]:
        """实时同步实盘大盘指数、涨跌停宽度与行业板块资金风口至拟真盘。"""
        payload: dict[str, Any] = {"refresh_now": refresh_now}
        if mirror_live_wind is not None:
            payload["mirror_live_wind"] = mirror_live_wind
        if live_shadow_enabled is not None:
            payload["live_shadow_enabled"] = live_shadow_enabled
        if shadow_strength is not None:
            payload["shadow_strength"] = shadow_strength
        r = self._client.post("/api/v1/sim/sync-live-wind", json=payload)
        r.raise_for_status()
        return r.json()

    def get_live_orderbook_radar(
        self,
        symbols: Optional[list[str]] = None,
        source_mode: str = "LIVE",
        refresh_live: bool = True,
    ) -> dict[str, Any]:
        """实时扫描五档主力托单墙、压单墙、封板强度与失衡度雷达。"""
        params: dict[str, Any] = {"source_mode": source_mode.upper(), "refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/live/orderbook-radar", params=params)
        r.raise_for_status()
        return r.json()

    def get_market_impact_curve(self, symbol: str, source_mode: str = "AUTO") -> dict[str, Any]:
        """获取个股 ¥5万~¥1000万 双向 L2 扫单冲击弹性曲线与 50bp 资金容量诊断。"""
        r = self._client.get(f"/api/v1/market/impact-curve/{symbol}", params={"source_mode": source_mode.upper()})
        r.raise_for_status()
        return r.json()

    def get_streak_ladder(self, force_refresh: bool = False) -> dict[str, Any]:
        """获取实盘连板梯队、空间总龙头、炸板率与涨停主线题材生态。"""
        r = self._client.get("/api/v1/market/streak-ladder", params={"force_refresh": str(force_refresh).lower()})
        r.raise_for_status()
        return r.json()

    def get_sim_fidelity_history(self) -> dict[str, Any]:
        """获取盘中 SIM vs LIVE 五档深度与逐笔频率拟合度时序监控。"""
        r = self._client.get("/api/v1/sim/fidelity-history")
        r.raise_for_status()
        return r.json()

    def sync_live_intraday(
        self,
        symbols: Optional[list[str]] = None,
        skip_user_active: bool = True,
    ) -> dict[str, Any]:
        """将今日 09:30 至此刻的真实 A 股分时走势与均价线无缝同步至拟真盘。"""
        r = self._client.post(
            "/api/v1/sim/sync-live-intraday",
            json={"symbols": symbols or [], "skip_user_active": skip_user_active},
        )
        r.raise_for_status()
        return r.json()

    def get_orb_vwap_scanner(
        self,
        symbols: Optional[list[str]] = None,
        source_mode: str = "LIVE",
        refresh_live: bool = True,
    ) -> dict[str, Any]:
        """扫描 15m/30m 开盘区间突破 (ORB) 状态、分时均价线站稳占比与回踩企稳信号。"""
        params: dict[str, Any] = {"source_mode": source_mode.upper(), "refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/market/orb-scanner", params=params)
        r.raise_for_status()
        return r.json()

    def calculate_smart_order_size(
        self,
        symbol: str,
        side: str = "BUY",
        risk_budget_pct: float = 1.5,
        stop_loss_pct: float = 3.0,
        max_slippage_bps: float = 25.0,
        max_book_participation_pct: float = 35.0,
        target_notional_rmb: Optional[float] = None,
        source_mode: str = "AUTO",
    ) -> dict[str, Any]:
        """流动性感知动态仓位与不打穿盘口测算器，自动输出建议下单股数与推荐拆单算法。"""
        payload: dict[str, Any] = {
            "symbol": symbol,
            "side": side.upper(),
            "risk_budget_pct": risk_budget_pct,
            "stop_loss_pct": stop_loss_pct,
            "max_slippage_bps": max_slippage_bps,
            "max_book_participation_pct": max_book_participation_pct,
            "source_mode": source_mode.upper(),
        }
        if target_notional_rmb is not None:
            payload["target_notional_rmb"] = target_notional_rmb
        r = self._client.post("/api/v1/orders/smart-size", json=payload)
        r.raise_for_status()
        return r.json()

    def get_execution_quality(self) -> dict[str, Any]:
        """获取全账户执行质量评分、加权滑点成本、Maker 占比与分盘股归因报告。"""
        r = self._client.get("/api/v1/account/execution-quality")
        r.raise_for_status()
        return r.json()

    def get_stylized_facts(self, symbols: Optional[list[str]] = None, refresh_live: bool = True) -> dict[str, Any]:
        """拟真 vs 实盘 1分钟收益率典型事实对照（波动率/厚尾/波动聚集/跳跃/平盘占比），可选用实盘数据重标定拟真价格过程。"""
        params: dict[str, Any] = {"refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/stylized-facts", params=params)
        r.raise_for_status()
        return r.json()

    def get_correlation_fidelity(self, symbols: Optional[list[str]] = None, refresh_live: bool = True) -> dict[str, Any]:
        """获取实盘 vs 拟真跨股日内相关性矩阵与多因子 PCA 联动载荷，并可选用今日实盘重标定拟真联动。"""
        params: dict[str, Any] = {"refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/correlation-fidelity", params=params)
        r.raise_for_status()
        return r.json()

    def calibrate_correlations(self, symbols: Optional[list[str]] = None) -> dict[str, Any]:
        """立即用今日实盘1分钟走势重拟合拟真盘跨股多因子 PCA 联动载荷。"""
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.post("/api/v1/sim/calibrate-correlations", params=params)
        r.raise_for_status()
        return r.json()

    def get_intraday_regime_profile(self, symbols: Optional[list[str]] = None, refresh_live: bool = True) -> dict[str, Any]:
        """获取全天6时段实盘 vs 拟真量能/波动解耦 U 型曲线及 11:30→13:00 午间跳空对照报告。"""
        params: dict[str, Any] = {"refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/intraday-regime-profile", params=params)
        r.raise_for_status()
        return r.json()

    def get_exchange_surveillance(self) -> dict[str, Any]:
        """获取沪深交易所实时异常交易操盘监控与四级梯度处罚状态。"""
        r = self._client.get("/api/v1/compliance/surveillance")
        r.raise_for_status()
        return r.json()

    def update_surveillance_config(
        self,
        enabled: Optional[bool] = None,
        enforcement_enabled: Optional[bool] = None,
        strict_mode: Optional[bool] = None,
        acknowledge_and_reset: bool = False,
    ) -> dict[str, Any]:
        """配置交易所实时操盘监管开关/严格模式，或提交整改申诉清零风险分与解除停权。"""
        payload: dict[str, Any] = {"acknowledge_and_reset": acknowledge_and_reset}
        if enabled is not None:
            payload["enabled"] = enabled
        if enforcement_enabled is not None:
            payload["enforcement_enabled"] = enforcement_enabled
        if strict_mode is not None:
            payload["strict_mode"] = strict_mode
        r = self._client.post("/api/v1/compliance/surveillance/config", json=payload)
        r.raise_for_status()
        return r.json()

    def get_orderbook_fidelity(self, symbols: Optional[list[str]] = None, refresh_live: bool = True) -> dict[str, Any]:
        """获取实盘 vs 拟真 L2 五档微结构拟真度（价差/厚度/坡度/OTR/OFI 微价预测相关性）。"""
        params: dict[str, Any] = {"refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/orderbook-fidelity", params=params)
        r.raise_for_status()
        return r.json()

    def get_auction_state(self, symbol: str) -> dict[str, Any]:
        """获取标的集合竞价微结构状态（试盘假封单/09:19撤假单/尾分钟放量）与涨跌停磁吸强度。"""
        r = self._client.get(f"/api/v1/market/auction-state/{symbol}")
        r.raise_for_status()
        return r.json()

    def get_realism_scorecard(self, symbols: Optional[list[str]] = None, refresh_live: bool = False) -> dict[str, Any]:
        """获取全维度 A 股五支柱实盘拟真度总评分卡与漂移诊断。"""
        params: dict[str, Any] = {"refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/realism-scorecard", params=params)
        r.raise_for_status()
        return r.json()

    def heal_sim_realism(self, symbols: Optional[list[str]] = None) -> dict[str, Any]:
        """一键闭环自愈标定拟真盘五档深度、1m典型事实与跨股PCA多因子联动。"""
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.post("/api/v1/sim/realism-heal", params=params)
        r.raise_for_status()
        return r.json()

    def get_tape_fidelity(self, symbols: Optional[list[str]] = None, refresh_live: bool = False) -> dict[str, Any]:
        """获取实盘 vs 拟真逐笔微结构（外盘占比/中位数与90分位手数/大单占比/连击自相关）拟真度报告。"""
        params: dict[str, Any] = {"refresh_live": str(refresh_live).lower()}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/tape-fidelity", params=params)
        r.raise_for_status()
        return r.json()

    def get_realism_history(self, run_watchdog_now: bool = False) -> dict[str, Any]:
        """获取6支柱实盘拟真度时序历史与后台闭环自愈引擎状态。"""
        r = self._client.get("/api/v1/sim/realism-history", params={"run_watchdog_now": str(run_watchdog_now).lower()})
        r.raise_for_status()
        return r.json()

    def configure_realism_auto_heal(
        self,
        enabled: Optional[bool] = None,
        drift_threshold_score: Optional[float] = None,
        interval_sec: Optional[float] = None,
    ) -> dict[str, Any]:
        """配置后台6支柱拟真度闭环自愈巡检参数。"""
        payload = {k: v for k, v in {
            "enabled": enabled,
            "drift_threshold_score": drift_threshold_score,
            "interval_sec": interval_sec,
        }.items() if v is not None}
        r = self._client.post("/api/v1/sim/realism-auto-heal/config", json=payload)
        r.raise_for_status()
        return r.json()

    def get_market_tactical_scanner(self, limit: int = 26) -> dict[str, Any]:
        """实时扫描全池标的的盘口主力战术、CVD量价底顶背离、假墙/冰山与两融高拥挤度。"""
        r = self._client.get("/api/v1/market/tactical-scanner", params={"limit": int(limit)})
        r.raise_for_status()
        return r.json()

    def get_tactical_orderflow(self, symbol: str) -> dict[str, Any]:
        """获取实时主力盘口战术与量价CVD背离诊断（压单吸筹/托单派发/洗盘挖坑/诱多假突破）。"""
        r = self._client.get(f"/api/v1/market/tactical-orderflow/{symbol}")
        r.raise_for_status()
        return r.json()

    def trigger_tactical_play(
        self,
        symbol: str,
        play_type: str = "PRESS_ACCUMULATE",
        duration_ticks: int = 18,
    ) -> dict[str, Any]:
        """触发真实 A 股盘中主力战术剧本用于盘口反博弈演练。"""
        r = self._client.post(
            "/api/v1/sim/tactical-play",
            json={"symbol": symbol, "play_type": play_type, "duration_ticks": duration_ticks},
        )
        r.raise_for_status()
        return r.json()

    def set_kline_campaign_stage(self, symbol: str, stage: str) -> dict[str, Any]:
        """主力周期导演台：一键切换指定标的的主力坐庄周期阶段。"""
        r = self._client.post("/api/v1/sim/kline-campaign/stage", json={"symbol": symbol, "stage": stage})
        r.raise_for_status()
        return r.json()

    def get_kline_campaign(self, symbol: str) -> dict[str, Any]:
        """获取指定标的的多日主力画线周期、MA5/10/20位置、今日K线剧本与做盘工艺评分。"""
        r = self._client.get(f"/api/v1/market/kline-campaign/{symbol}")
        r.raise_for_status()
        return r.json()

    def simulate_days(
        self,
        days: int = 10,
        symbols: Optional[list[str]] = None,
        advance_account_day: bool = True,
    ) -> dict[str, Any]:
        """连续模拟多日 A 股主力画线走势（默认覆盖全部自选池股票）。"""
        r = self._client.post(
            "/api/v1/sim/simulate-days",
            json={"days": days, "symbols": symbols or [], "advance_account_day": advance_account_day},
        )
        r.raise_for_status()
        return r.json()

    def get_market_kline_audit(self, symbols: Optional[list[str]] = None) -> dict[str, Any]:
        """获取全市场多日主力 K 线做盘工艺体检报告。"""
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = ",".join(symbols)
        r = self._client.get("/api/v1/sim/market-kline-audit", params=params)
        r.raise_for_status()
        return r.json()

    def get_mainline_rotation(self) -> dict[str, Any]:
        """获取当前 A 股多日主线板块轮动状态与高低切换历史。"""
        r = self._client.get("/api/v1/market/mainline-rotation")
        r.raise_for_status()
        return r.json()
