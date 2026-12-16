from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.api.agent_tools import build_agent_observation, dispatch_agent_tool, get_llm_tool_schemas
from backend.api.security import SecurityAndRateLimitMiddleware, SecurityGate
from backend.engine.backtest import run_kline_backtest, run_parameter_optimization, run_portfolio_backtest
from backend.engine.walkforward import run_monte_carlo_simulation, run_walk_forward_validation
from backend.engine.manager import MarketManager
from backend.engine.rules import normalize_symbol
from backend.models import (
    AlertRuleCreateRequest,
    AlphaRankRequest,
    ArenaBotConfigRequest,
    ArenaToggleRequest,
    BacktestOptimizeRequest,
    BacktestRequest,
    BasketOrderRequest,
    BuyToCoverRequest,
    CatalystShockRequest,
    CircuitBreakerConfigRequest,
    CorporateActionRequest,
    CorrelationMatrixRequest,
    CreateBoardSniperRequest,
    CreateConditionalOrderRequest,
    CreateGridRequest,
    CreateOcoOrderRequest,
    ModifyAlgoTaskRequest,
    TrainerActionRequest,
    TrainerStartRequest,
    CreatePairsAlgoRequest,
    CreatePovRequest,
    CreateSniperRequest,
    CreateSubAccountRequest,
    CreateTrailingStopRequest,
    CreateTwapRequest,
    CreateVwapRequest,
    ExecutionSimRequest,
    HydrateHotStocksRequest,
    ImpactMatrixRequest,
    LiveCalibrationRequest,
    LiveWindSyncRequest,
    MarginConfigRequest,
    MarginLiquidationRequest,
    MarginRepayRequest,
    MonteCarloRequest,
    PairsAnalyzeRequest,
    PlaceOrderRequest,
    PortfolioBacktestRequest,
    PortfolioOptimizeRequest,
    RealismAutoHealConfigRequest,
    RebalanceRequest,
    RecordingStartRequest,
    ReplayStepRequest,
    ReplaceOrderRequest,
    ResetAccountRequest,
    RrgRequest,
    ScreenerRequest,
    ShortSellRequest,
    SetCampaignStageRequest,
    SimControlRequest,
    SimulateDaysRequest,
    SmartOrderSizeRequest,
    StressTestRequest,
    SurveillanceConfigRequest,
    SyncLiveIntradayRequest,
    TriggerTacticalPlayRequest,
    WalkForwardRequest,
    WebhookCreateRequest,
)


_DEFAULT_PERSIST = (
    None
    if ("PYTEST_CURRENT_TEST" in os.environ or os.environ.get("THS_SIM_DISABLE_PERSIST") == "1")
    else Path(__file__).resolve().parent.parent / "data" / "account_state.json"
)
manager = MarketManager(persist_path=_DEFAULT_PERSIST)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await manager.start()
    try:
        yield
    finally:
        await manager.stop()


app = FastAPI(
    title="THS-Sim 高拟真A股盘口撮合模拟盘 & 模型交易接口",
    description=(
        "内置真实价格优先/时间优先 FIFO 订单簿撮合引擎 + 腾讯/新浪实时A股五档盘口接入。"
        "严格受买量/卖量深度限制、T+1交收与涨跌停板约束，并提供完整 REST/WebSocket/Function-Calling 模型接入交易口。"
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
security_gate = SecurityGate()
app.add_middleware(SecurityAndRateLimitMiddleware, gate=security_gate)


class AgentExecuteRequest(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    model_id: str = Field(default="external-llm")


class DemoBotToggleRequest(BaseModel):
    enabled: bool
    symbol: Optional[str] = None


# ==================== System & Status ====================

@app.get("/api/v1/status")
async def get_status():
    return manager.get_system_status()


@app.post("/api/v1/sim/control")
async def sim_control(req: SimControlRequest):
    try:
        return await manager.apply_control(req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== Market Data ====================

@app.get("/api/v1/market/watchlist")
async def get_watchlist():
    return {"items": manager.get_watchlist_summary(), "active_symbol": manager.active_symbol}


@app.get("/api/v1/market/search")
async def search_stocks(q: str = Query(..., min_length=1)):
    # Combine local watchlist match + live Tencent Smartbox search
    ql = q.strip().lower()
    local_hits = []
    for sym, meta in manager.metas.items():
        if ql in sym or ql in meta.code or ql in meta.name.lower():
            local_hits.append({
                "symbol": sym,
                "code": meta.code,
                "name": meta.name,
                "market": meta.market,
                "pinyin": "",
                "type": meta.board,
            })
    remote_hits = await manager.feed.search_stocks(q, limit=12)
    seen = {h["symbol"] for h in local_hits}
    for rh in remote_hits:
        if rh["symbol"] not in seen:
            local_hits.append(rh)
            seen.add(rh["symbol"])
    return {"results": local_hits[:15]}


@app.post("/api/v1/market/watchlist/{symbol}")
async def add_to_watchlist(symbol: str):
    try:
        meta = await manager.ensure_symbol(symbol)
        manager.set_active_symbol(meta.symbol)
        await manager._broadcast_state_frame(include_account=False)
        return {"meta": meta.model_dump(), "orderbook": manager.get_orderbook(meta.symbol).model_dump()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/v1/market/watchlist/{symbol}")
async def remove_from_watchlist(symbol: str):
    try:
        return await manager.remove_from_watchlist(symbol)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/market/active/{symbol}")
async def set_active_symbol(symbol: str):
    try:
        meta = await manager.ensure_symbol(symbol)
        manager.set_active_symbol(meta.symbol)
        await manager._broadcast_state_frame(include_account=False)
        return {"active_symbol": meta.symbol}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/orderbook/{symbol}")
async def get_orderbook(symbol: str):
    try:
        meta = await manager.ensure_symbol(symbol)
        return manager.get_orderbook(meta.symbol).model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/ticks/{symbol}")
async def get_ticks(symbol: str, limit: int = Query(80, ge=1, le=250)):
    try:
        meta = await manager.ensure_symbol(symbol)
        return {"symbol": meta.symbol, "ticks": [t.model_dump() for t in manager.get_ticks(meta.symbol, limit=limit)]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/intraday/{symbol}")
async def get_intraday(symbol: str):
    try:
        meta = await manager.ensure_symbol(symbol)
        return {
            "symbol": meta.symbol,
            "prev_close": meta.prev_close,
            "limit_up": meta.limit_up,
            "limit_down": meta.limit_down,
            "points": [p.model_dump() for p in manager.get_intraday(meta.symbol)],
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/intraday-5d/{symbol}")
async def get_intraday_5d(symbol: str):
    try:
        return await manager.get_intraday_5d_async(symbol)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/board-seal-trace/{symbol}")
async def get_board_seal_trace(symbol: str):
    try:
        meta = await manager.ensure_symbol(symbol)
        return manager.sim_engines[meta.symbol].get_board_seal_trace()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/radar-alerts")
async def get_market_radar_alerts(limit: int = Query(default=24, ge=1, le=50), category: str = Query(default="ALL")):
    return manager.get_radar_alerts(limit=limit, category=category)


@app.post("/api/v1/trainer/start")
async def start_kline_trainer(req: TrainerStartRequest):
    """开启同花顺「K线双盲训练营」新局（隐藏真实代码与日期，支持 T+1 / 费用模拟与结业揭晓评分）。"""
    try:
        res = await manager.start_kline_trainer_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/trainer/action")
async def trainer_action(req: TrainerActionRequest):
    """在 K 线双盲训练营中执行 买入 / 卖出 / 观望推进下一根日K / 提前揭晓。"""
    try:
        res = manager.trainer_action(req)
        return res.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/v1/trainer/history")
async def get_kline_trainer_history():
    """获取 K 线双盲训练营历史战绩统计、评级分布与复盘明细。"""
    return manager.get_trainer_history().model_dump()


@app.get("/api/v1/trainer/{session_id}")
async def get_kline_trainer_session(session_id: str):
    try:
        res = manager.get_trainer_session(session_id)
        return res.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/v1/market/index-intraday/{symbol}")
async def get_index_intraday(symbol: str):
    sym = normalize_symbol(symbol)
    pts = await manager.feed.fetch_intraday(sym)
    idx_meta = manager.indices.get(sym, {})
    return {
        "symbol": sym,
        "meta": idx_meta,
        "points": [p.model_dump() for p in pts],
    }


@app.get("/api/v1/market/klines/{symbol}")
async def get_klines(
    symbol: str,
    period: str = Query("1d", pattern="^(1m|5m|15m|30m|60m|120m|1d|1w|1M|1Q|1Y)$"),
):
    try:
        meta = await manager.ensure_symbol(symbol)
        bars = await manager.get_klines_async(meta.symbol, period=period)
        return {
            "symbol": meta.symbol,
            "period": period,
            "bars": [b.model_dump() for b in bars],
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/financials/{symbol}")
async def get_company_financials(symbol: str):
    """获取真实企业财务数据 F10（季报/年报主要指标、资产负债表与现金流摘要、主营业务构成、公司概况及实时估值）。"""
    try:
        data = await manager.get_financials_async(symbol)
        return data.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/news")
async def get_live_news(limit: int = Query(25, ge=1, le=50)):
    """获取实时 7×24 A股与全球财经快讯流。"""
    items = await manager.get_live_news_async(limit=limit)
    return {"items": [it.model_dump() for it in items]}


@app.get("/api/v1/market/breadth")
async def get_market_breadth(limit: int = Query(16, ge=4, le=40)):
    """获取全市场 A 股实时涨停池（连板天梯/首封时间）与跌停情绪广度数据。"""
    snap = await manager.get_market_breadth_async(pool_limit=limit)
    return snap.model_dump()


@app.get("/api/v1/market/sim-breadth")
async def get_sim_market_breadth():
    """获取仿真全市场实时涨跌分布直方图、情绪温度计（0-100）、主线板块与多日累计腾落指数（ADL）。"""
    return manager.get_sim_market_breadth().model_dump()


@app.get("/api/v1/market/capital-flow/{symbol}")
async def get_capital_flow(symbol: str, days: int = Query(10, ge=3, le=20)):
    """获取个股真实主力资金流向（超大单/大单/中单/小单净流入及近 N 日主力净流向柱状图）。"""
    try:
        res = await manager.get_capital_flow_async(symbol, days=days)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/lhb-margin/{symbol}")
async def get_margin_and_lhb(symbol: str):
    """获取个股真实融资融券余额（近10日）与龙虎榜历史及前五买卖机构/游资营业部席位。"""
    try:
        res = await manager.get_margin_and_lhb_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/microstructure/{symbol}")
async def get_microstructure_analytics(symbol: str):
    """获取机构级订单簿微观结构指标（L1/L5/L10 OBI、Microprice 微价偏斜、VPIN 订单流毒性、Kyle's Lambda 1%冲击容量与 10万~1000万 扫盘滑点曲线）。"""
    try:
        meta = await manager.ensure_symbol(symbol)
        return manager.get_microstructure_analytics(meta.symbol).model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/sector-flows")
async def get_sector_flows(
    board_type: str = Query("INDUSTRY", pattern="^(INDUSTRY|CONCEPT)$"),
    limit: int = Query(15, ge=5, le=50),
):
    """获取全市场 A 股实时行业/概念板块主力资金净流入与净流出排行（含板块领涨龙头）。"""
    res = await manager.get_sector_flows_async(board_type=board_type, limit=limit)
    return res.model_dump()


@app.post("/api/v1/market/screener")
async def screen_market(req: ScreenerRequest):
    """机构级多因子实时条件选股器（支持涨跌幅、盘口 OBI 失衡度、VPIN、1%冲击容量、换手率、PE/市值/板块/流动性分层多维筛选与排序）。"""
    res = await manager.run_screener_async(req)
    return res.model_dump()


@app.get("/api/v1/market/abnormal-monitor/{symbol}")
async def get_abnormal_monitor(symbol: str):
    """获取 A 股交易所真实异动与严重异动监管预警（3日偏离±20%/±30%/±12%红线、10日+100%/30日+200%严重异动偏离及次日触发参考价）。"""
    try:
        res = await manager.get_abnormal_monitor_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/factors/{symbol}")
async def get_quant_factors(symbol: str):
    """获取机构级多维量化因子库（动量、均线多空排列、Wilder RSI、KDJ、布林 Z-Score、ATR、年化波动、Amihud 非流动性、量比、盘口 OBI/微价/VPIN 与综合 Alpha 评分）。"""
    try:
        res = await manager.get_quant_factors_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/chip-profile/{symbol}")
async def get_chip_profile(
    symbol: str,
    bins: int = Query(40, ge=16, le=80),
    as_of: Optional[str] = Query(None, description="可选历史/模拟截止日期 YYYY-MM-DD（用于 K 线筹码复盘）"),
):
    """A股经典移动筹码分布（CYQ）：基于真实历史换手率衰减的三角成本分布模型，输出获利盘比例、平均成本、筹码峰、90%/70% 集中度、筹码支撑与压力位。"""
    try:
        res = await manager.get_chip_profile_async(symbol, num_bins=bins, as_of=as_of)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/calendar/{symbol}")
async def get_corporate_calendar(symbol: str):
    """获取真实 A 股上市公司财报披露日历与分红送转（股权登记/除权除息）大事记。"""
    try:
        res = await manager.get_corporate_calendar_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/footprint/{symbol}")
async def get_orderflow_footprint(symbol: str, limit: int = Query(200, ge=20, le=500)):
    """机构级盘口订单流足迹图 (Orderflow Footprint & Volume Profile)：输出主控成交峰 POC、70% 价值区 VAH/VAL、分价位主动买卖失衡与 CVD 累计量价背离监测。"""
    try:
        res = await manager.get_orderflow_footprint_async(symbol, limit=limit)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/mtf-confluence/{symbol}")
async def get_mtf_confluence(symbol: str):
    """多周期技术共振扫描器（并发评估 5分/15分/60分/日K 的均线、MACD 柱、Wilder RSI 与动量，输出综合共振得分与多空结论）。"""
    try:
        res = await manager.get_mtf_confluence_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/volume-profile/{symbol}")
async def get_stock_volume_profile(symbol: str, refresh: bool = Query(False)):
    """获取单只股票专属实盘交易量画像（腾讯逐笔频次/午盘手数分位数 p25-p90 / 5日与20日真实日均成交额与波动率 / 散户与大单占比 / 同花顺人气排名），并同步标定仿真盘。"""
    try:
        res = await manager.get_stock_volume_profile_async(symbol, refresh=refresh)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/attention/{symbol}")
async def get_market_attention(symbol: str):
    """获取个股实时市场曝光度与散户入场率状态（监测中小盘拉升触发短线精灵 → 登涨幅榜/人气热榜被看见 → 散户入场率与买盘承接爆发）。"""
    try:
        res = await manager.get_market_attention_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/hot-rank")
async def get_ths_hot_rank(limit: int = Query(50, ge=5, le=100)):
    """获取真实同花顺实时人气热榜 Top 100（热度值、涨跌幅、连板/人气标签与核心概念）。"""
    res = await manager.get_ths_hot_rank_async(limit=limit)
    return res.model_dump()


@app.get("/api/v1/market/sector-contagion")
async def get_sector_contagion():
    """获取实时板块/概念龙头联动共振雷达（监测龙头拉升/封板/炸板大面及向同板块与同概念中小盘标的传导的曝光度与漂移溢出）。"""
    return manager.get_sector_contagion().model_dump()


@app.get("/api/v1/market/sim-lhb/{symbol}")
async def get_sim_lhb(symbol: str):
    """获取个股实时仿真龙虎榜买卖前五席位（精确归因我方自营席位、游资、主力、机构量化与拉萨散户买卖净额及上榜排名）。"""
    try:
        res = await manager.get_sim_lhb_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/sim-capital-flow/{symbol}")
async def get_sim_capital_flow(symbol: str):
    """获取仿真盘个股实时日内四层资金流向（超大单/大单/中单/小单净流入、主力vs散户流向格局判定与逐分钟博弈曲线）。"""
    try:
        res = await manager.get_sim_capital_flow_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/regime/{symbol}")
async def get_market_regime(symbol: str):
    """量化市场状态识别引擎（Hurst 指数、Wilder ADX/+DI/-DI、Kaufman 效率比、波动率挤压/扩张状态及推荐适配策略）。"""
    try:
        res = await manager.get_market_regime_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/patterns/{symbol}")
async def get_chart_patterns(symbol: str):
    """经典 A 股 K 线与量价形态扫描器（阳包阴/阴包阳/金针探底/避雷针/启明星/黄昏星/天量滞涨/20日突破/W双底/M双头）。"""
    try:
        res = await manager.get_chart_patterns_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/key-levels/{symbol}")
async def get_key_levels(symbol: str):
    """实时关键阻力支撑与分时 VWAP ±1σ/±2σ 偏离带雷达（综合筹码峰、枢轴点、20日高低、盘口大单墙、涨跌停与整数关口并计算盈亏比）。"""
    try:
        res = await manager.get_key_levels_async(symbol)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/sim/catalyst")
async def inject_sim_catalyst(req: CatalystShockRequest):
    """向仿真盘注入突发公告/政策催化剂冲击（业绩预增/政策重磅/重大订单/监管问询/大额减持/业绩暴雷），瞬时触发盘口撤单、热度跃迁与同板块共振传导。"""
    try:
        res = await manager.inject_catalyst_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/sim/calibrate-from-live")
async def calibrate_sim_from_live(req: Optional[LiveCalibrationRequest] = None):
    """实盘抄盘标定引擎：实时采集腾讯连续竞价五档深度/价差/盘中逐笔频率与同花顺人气热榜，无损锚定更新拟真盘微观结构并输出 SIM vs LIVE 拟合报告。"""
    try:
        res = await manager.calibrate_sim_from_live_async(req or LiveCalibrationRequest())
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/sim/calibration-report")
async def get_live_calibration_report(symbols: Optional[str] = Query(None)):
    """获取当前拟真盘与实时实盘的逐标的五档深度、价差、成交频率对比标定报告（零网络延迟即时返回）。"""
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    return manager.get_live_calibration_report(symbols=sym_list).model_dump()


@app.get("/api/v1/market/live-wind")
async def get_live_market_wind():
    """获取当前实盘大盘指数、涨跌停情绪宽度、热点概念与行业板块风口映射状态。"""
    return manager.get_live_market_wind().model_dump()


@app.post("/api/v1/sim/sync-live-wind")
async def sync_live_market_wind(req: Optional[LiveWindSyncRequest] = None):
    """实时同步实盘大盘指数、涨跌停宽度与行业板块资金风口至拟真盘，并可一键开关实盘影子跟踪 (LIVE_SHADOW)。"""
    res = await manager.sync_live_market_wind_async(req or LiveWindSyncRequest())
    return res.model_dump()


@app.get("/api/v1/live/orderbook-radar")
async def get_live_orderbook_radar(
    symbols: Optional[str] = Query(None),
    refresh_live: bool = Query(True),
    source_mode: str = Query("LIVE"),
):
    """实盘/拟真五档盘口异动雷达：实时扫描主力托单墙、压单墙、封板强度、五档失衡度 OBI 与微价偏移。"""
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_live_orderbook_radar_async(
        symbols=sym_list,
        refresh_live=refresh_live,
        source_mode=source_mode,
    )
    return res.model_dump()


@app.get("/api/v1/market/impact-curve/{symbol}")
async def get_market_impact_curve(
    symbol: str,
    source_mode: str = Query("AUTO"),
):
    """单股多资金档位 (¥5万~¥1000万) L2 扫单滑点冲击弹性曲线、Kyle's Lambda 及 50bp 资金容量诊断。"""
    try:
        res = await manager.get_impact_curve_async(symbol, source_mode=source_mode)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/market/streak-ladder")
async def get_streak_ladder(force_refresh: bool = Query(False)):
    """实盘连板梯队、空间总龙头、炸板率/封板率与主线涨停题材生态（并自动反哺拟真盘封板博弈强度）。"""
    res = await manager.get_streak_ladder_async(force_refresh=force_refresh)
    return res.model_dump()


@app.get("/api/v1/sim/fidelity-history")
async def get_sim_fidelity_history():
    """查询盘中历次实盘抄盘标定的 SIM vs LIVE 五档深度与逐笔频率拟合度时序监控。"""
    return manager.get_sim_fidelity_history().model_dump()


@app.post("/api/v1/sim/sync-live-intraday")
async def sync_live_intraday(req: Optional[SyncLiveIntradayRequest] = None):
    """一键将今日实盘 09:30 至此刻的真实分时走势、均价线与每分钟量能柱无缝同步注入空闲拟真盘标的。"""
    res = await manager.sync_live_intraday_async(req or SyncLiveIntradayRequest())
    return res.model_dump()


@app.get("/api/v1/market/orb-scanner")
async def get_orb_scanner(
    symbols: Optional[str] = Query(None),
    source_mode: str = Query("LIVE"),
    refresh_live: bool = Query(True),
):
    """开盘区间突破 (15m/30m ORB) 与分时均价线站稳率/回踩企稳量化扫描器。"""
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_orb_scanner_async(
        symbols=sym_list,
        source_mode=source_mode,
        refresh_live=refresh_live,
    )
    return res.model_dump()


@app.post("/api/v1/orders/smart-size")
async def calculate_smart_order_size(req: SmartOrderSizeRequest):
    """流动性感知动态仓位与不打穿盘口测算器：联立风险预算、现金/T+1持仓、科创板整手规则与实时L2滑点/深度约束，自动推荐最优拆单算法。"""
    try:
        res = await manager.compute_smart_order_size_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/account/execution-quality")
async def get_execution_quality():
    """全账户执行质量评分与隐性冲击成本归因：按盘股分层 (MICRO/SMALL/MID/MEGA) 与委托类型拆分滑点、价格改善与 Maker 被动成交占比。"""
    return manager.get_execution_quality().model_dump()


@app.get("/api/v1/sim/stylized-facts")
async def get_stylized_facts(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股"),
    refresh_live: bool = Query(True, description="是否抓取今日实盘分钟数据并重新标定拟真波动参数"),
):
    """拟真 vs 实盘 1分钟收益率典型事实对照（波动率/厚尾/波动聚集/买卖跳动/跳跃/平盘占比），并用实盘数据重标定拟真价格过程。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_stylized_facts_async(symbols=syms, refresh_live=refresh_live)
    return res.model_dump()


@app.get("/api/v1/sim/correlation-fidelity")
async def get_correlation_fidelity(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前20只"),
    refresh_live: bool = Query(True, description="是否抓取今日实盘1分钟曲线并拟合多因子PCA联动载荷"),
):
    """实盘 vs 拟真 跨股日内相关性矩阵对照与多因子（大盘/风格跷跷板/板块）PCA 联动标定。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_correlation_fidelity_async(symbols=syms, refresh_live=refresh_live)
    return res.model_dump()


@app.post("/api/v1/sim/calibrate-correlations")
async def calibrate_sim_correlations(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前20只"),
):
    """立即拉取今日实盘分钟走势并重拟合全市场多因子 PCA 联动载荷，注入拟真盘实时驱动同板块共振与风格跷跷板效应。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_correlation_fidelity_async(symbols=syms, refresh_live=True)
    return res.model_dump()


@app.get("/api/v1/sim/intraday-regime-profile")
async def get_intraday_regime_profile(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前15只"),
    refresh_live: bool = Query(True, description="是否刷新今日实盘分时以重标定量-波解耦 U 型曲线"),
):
    """全天6时段实盘 vs 拟真量能/波动 U 型曲线对照（早盘09:30冲高、午间11:30->13:00休市跳空、尾盘14:30放量缩波）。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_intraday_regime_profile_async(symbols=syms, refresh_live=refresh_live)
    return res.model_dump()


@app.get("/api/v1/sim/orderbook-fidelity")
async def get_orderbook_fidelity(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前20只"),
    refresh_live: bool = Query(True, description="是否刷新腾讯实时五档快照进行盘口对照"),
):
    """实时对照实盘与拟真 L2 五档微结构（价差bps/五档厚度/一档占比/挂单坡度/报撤成比OTR/Cont-Kukanov-Stoikov OFI微价预测性）。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_orderbook_fidelity_async(symbols=syms, refresh_live=refresh_live)
    return res.model_dump()


@app.get("/api/v1/market/auction-state/{symbol}")
async def get_auction_state(symbol: str):
    """获取集合竞价实时微结构状态（09:15-09:20 假封板试盘与09:19撤假单、09:24/14:59 尾分钟放量冲刺、以及连续竞价涨跌停磁吸效应）。"""
    res = await manager.get_auction_state_async(symbol)
    return res.model_dump()


@app.get("/api/v1/market/tactical-scanner")
async def get_market_tactical_scanner(limit: int = 60):
    """全市场自选池盘口主力战术、CVD 量价底顶背离、假墙/冰山与两融高拥挤实时扫描器。"""
    return manager.get_market_tactical_scanner(limit=limit).model_dump()


@app.get("/api/v1/market/tactical-orderflow/{symbol}")
async def get_tactical_orderflow(symbol: str):
    """获取实时主力盘口战术与量价订单流背离引擎诊断（压单吸筹/托单派发/洗盘挖坑/诱多假突破、CVD底顶背离、异常压托墙与暗盘冰山检测）。"""
    res = await manager.get_tactical_orderflow_async(symbol)
    return res.model_dump()


@app.post("/api/v1/sim/tactical-play")
async def trigger_tactical_play(req: TriggerTacticalPlayRequest):
    """主动触发真实 A 股盘中主力战术剧本（压单吸筹/托单派发/洗盘挖坑/诱多假突破），用于盘口识别与反博弈演练。"""
    res = await manager.trigger_tactical_play_async(req)
    return res.model_dump()


@app.get("/api/v1/market/kline-campaign/{symbol}")
async def get_kline_campaign(symbol: str):
    """查询任意标的的多日主力画线/坐庄周期（箱体吸筹/黄金坑洗盘/放量突破回踩/沿MA5主升画线/高位做头派发/阴跌修复）、今日画线剧本与K线工艺评分。"""
    res = await manager.get_kline_campaign_async(symbol)
    return res.model_dump()


@app.post("/api/v1/sim/kline-campaign/stage")
async def set_kline_campaign_stage(req: SetCampaignStageRequest):
    """主力周期导演台：一键将指定标的切换至六大经典坐庄阶段并即时重排今日画线剧本。"""
    try:
        res = await manager.set_kline_campaign_stage_async(req)
        return res.model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/sim/simulate-days")
async def simulate_multi_days(req: SimulateDaysRequest):
    """对全部自选池股票（或指定标的）连续模拟多日 A 股走势：各股主力按 MA5/10/20 与多日坐庄周期协同画 K 线（含大盘/板块联动风向）。"""
    res = await manager.simulate_multi_days_async(req)
    return res.model_dump()


@app.get("/api/v1/sim/market-kline-audit")
async def get_market_kline_audit(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=全部自选股"),
):
    """全市场多日主力 K 线做盘工艺体检（阶段分布、阳包阴/护缺口/回踩颈线/W底高阶组合剧本、当前主线板块与全池工艺评分）。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_market_kline_audit_async(symbols=syms)
    return res.model_dump()


@app.get("/api/v1/market/mainline-rotation")
async def get_mainline_rotation():
    """获取当前 A 股多日主线板块轮动状态（当前领涨主线、阶段点火/高潮/退潮、领涨龙头、跷跷板防御板块与历次高低切换记录）。"""
    return manager.get_mainline_rotation().model_dump()


@app.get("/api/v1/sim/realism-scorecard")
async def get_realism_scorecard(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前12只"),
    refresh_live: bool = Query(False, description="是否同步拉取最新实盘五档与分时进行实时对照"),
):
    """全维度 A 股实盘拟真度总评分卡（融合 L2五档 / 1m典型事实 / 逐笔微结构 / 跨股PCA联动 / 6时段量波U型曲线 / 交易所制度 六大支柱）。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_realism_scorecard_async(symbols=syms, refresh_live=refresh_live)
    return res.model_dump()


@app.get("/api/v1/sim/stock-fidelity/{symbol}")
async def get_stock_fidelity(
    symbol: str,
    refresh_live: bool = Query(False, description="是否刷新最新实盘五档进行实时对照"),
):
    """单只股票实时实盘拟真度体检（聚合 L2五档盘口 / 逐笔微结构 / 1m典型事实 / 主力K线工艺，专供交易主界面一键弹出体检）。"""
    try:
        meta = await manager.ensure_symbol(symbol)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    sym = meta.symbol
    ob_res, tp_res, sf_res = await asyncio.gather(
        manager.get_orderbook_fidelity_async(symbols=[sym], refresh_live=refresh_live),
        manager.get_tape_fidelity_async(symbols=[sym], refresh_live=False),
        manager.get_stylized_facts_async(symbols=[sym], refresh_live=False),
    )
    ob_it = ob_res.items[0].model_dump() if ob_res.items else None
    tp_it = tp_res.items[0].model_dump() if tp_res.items else None
    sf_it = sf_res.items[0].model_dump() if sf_res.items else None
    sim = manager.sim_engines.get(sym)
    craft_sc = float(sim.get_kline_campaign_snapshot().get("kline_craftsmanship_score", 90.0)) if sim else 90.0
    scores: list[tuple[float, float]] = []
    if ob_it is not None:
        scores.append((float(ob_it.get("fidelity_score", 80.0)), 0.42))
    if tp_it is not None:
        scores.append((float(tp_it.get("tape_fidelity_score", 75.0)), 0.36))
    if sf_it is not None and float(sf_it.get("fidelity_score", 0.0)) > 0:
        scores.append((float(sf_it["fidelity_score"]), 0.22))
    w_sum = sum(w for _, w in scores) or 1.0
    overall = round(sum(s * w for s, w in scores) / w_sum, 1) if scores else 80.0
    grade = "S" if overall >= 88.0 else ("A" if overall >= 80.0 else ("B" if overall >= 70.0 else "C"))
    return {
        "symbol": sym,
        "name": meta.name,
        "cap_tier": sim._cap_tier() if sim else "MID",
        "overall_score": overall,
        "grade": grade,
        "kline_craft_score": round(craft_sc, 1),
        "l2": ob_it,
        "tape": tp_it,
        "stylized": sf_it,
    }


@app.post("/api/v1/sim/realism-heal")
async def heal_sim_realism(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前12只"),
):
    """一键闭环自愈标定：自动对 L2五档深度、1分钟随机波动典型事实与跨股PCA多因子联动执行实盘重标定，并返回修复前后评分对比。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.heal_sim_realism_async(symbols=syms)
    return res.model_dump()


@app.get("/api/v1/sim/realism-history")
async def get_realism_history(
    run_watchdog_now: bool = Query(False, description="True 时立即执行一次后台闭环漂移巡检与必要自愈再返回时序记录"),
):
    """查询 6 支柱实盘拟真度时序评分曲线、盘口深度偏离遥测与后台闭环自愈引擎运行状态。"""
    if run_watchdog_now:
        await manager.run_realism_watchdog_once_async()
    return manager.get_realism_history().model_dump()


@app.post("/api/v1/sim/realism-auto-heal/config")
async def configure_realism_auto_heal(req: RealismAutoHealConfigRequest):
    """动态配置后台 6 支柱拟真度闭环自愈巡检（开关、总分触发阈值、巡检间隔秒数）。"""
    return manager.configure_realism_auto_heal(req).model_dump()


@app.get("/api/v1/sim/tape-fidelity")
async def get_tape_fidelity(
    symbols: Optional[str] = Query(None, description="逗号分隔代码，留空=自选股前15只"),
    refresh_live: bool = Query(False, description="是否刷新腾讯实时内外盘快照对照"),
):
    """实时对照实盘与拟真逐笔成交微结构（外盘主动买占比/中位数与90分位手数/大单占比/同向连击自相关）。"""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    res = await manager.get_tape_fidelity_async(symbols=syms, refresh_live=refresh_live)
    return res.model_dump()


@app.get("/api/v1/market/shortline-radar")
async def get_shortline_radar(
    symbol: Optional[str] = Query(None),
    event_type: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
):
    """同花顺级全市场实时短线精灵异动流（火箭发射/高台跳水/大笔扫货砸盘/封涨停/炸板回封/登榜被看见/板块龙头共振/尾盘抢筹）。"""
    return manager.get_shortline_radar(symbol=symbol, event_type=event_type, limit=limit).model_dump()


@app.get("/api/v1/market/emotion-cycle")
async def get_emotion_cycle():
    """A 股短线情绪周期温度计（融合实盘涨跌停广度/连板高度与仿真盘封板率/炸板大面，输出冰点/修复/发酵/高潮/退潮分歧五阶段与仓位上限指引）。"""
    res = await manager.get_emotion_cycle_async()
    return res.model_dump()


@app.post("/api/v1/market/hydrate-hot-stocks")
async def hydrate_hot_stocks(req: HydrateHotStocksRequest):
    """从同花顺实时人气热榜自动筛选指定市值分层（如 MICRO/SMALL/MID 中小盘），批量抓取真实逐笔量能 DNA 并可选加入自选池标定仿真引擎。"""
    res = await manager.hydrate_hot_stocks_async(req)
    return res.model_dump()


@app.post("/api/v1/market/impact-matrix")
async def compute_impact_matrix(req: ImpactMatrixRequest):
    """跨盘股真实量能冲击对比实验室：以统一金额（默认 ¥100万）无损对比各股的真实逐笔频次、20日ADV、1%冲击容量与买卖扫盘滑点/砸空状态。"""
    res = await manager.compute_impact_matrix_async(req)
    return res.model_dump()


@app.get("/healthz")
async def healthz():
    """轻量级进程存活探针 (Liveness Probe)。"""
    return {"status": "ok", "uptime_sec": round(manager.get_system_metrics().uptime_sec, 2)}


@app.get("/readyz")
async def readyz():
    """服务就绪探针 (Readiness Probe)：校验撮合引擎、监控池与实时行情连接状态。"""
    st = manager.get_system_status()
    return {
        "ready": len(manager.metas) > 0,
        "mode": st["mode"],
        "symbols_loaded": len(manager.metas),
        "live_connected": st["live_connected"],
        "active_account_id": manager.active_account_id,
    }


@app.post("/api/v1/alerts")
async def create_alert_rule(req: AlertRuleCreateRequest):
    """创建服务端实时价格 / 涨跌幅 / L2 盘口失衡 (OBI) / 毒性流 (VPIN) / 涨跌停封板预警规则，触发时同步写入审计日志并异步推送 Webhook。"""
    try:
        rec = await manager.create_alert_rule(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/alerts")
async def list_alert_rules(symbol: Optional[str] = None, active_only: bool = False):
    """列出所有服务端预警规则（支持按标的与生效状态筛选）。"""
    sym = normalize_symbol(symbol) if symbol else None
    return {"alerts": [r.model_dump() for r in manager.alerts.list_rules(symbol=sym, active_only=active_only)]}


@app.delete("/api/v1/alerts/triggered")
async def clear_triggered_alerts():
    """一键清除所有已触发的服务端预警规则。"""
    removed = manager.alerts.clear_triggered()
    return {"cleared_count": removed}


@app.post("/api/v1/alerts/{alert_id}/rearm")
async def rearm_alert_rule(alert_id: str):
    """重新启用已触发的服务端预警规则并立即评估一次。"""
    rec = manager.alerts.rearm_rule(alert_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"未找到预警规则: {alert_id}")
    manager.evaluate_alerts(rec.symbol)
    return manager.alerts.rules.get(alert_id, rec).model_dump()


@app.delete("/api/v1/alerts/{alert_id}")
async def delete_alert_rule(alert_id: str):
    """删除指定服务端预警规则。"""
    if not manager.alerts.delete_rule(alert_id):
        raise HTTPException(status_code=404, detail=f"未找到预警规则: {alert_id}")
    return {"deleted": alert_id}


@app.post("/api/v1/alerts/evaluate")
async def evaluate_alert_rules(symbol: Optional[str] = None):
    """手动立即评估所有活跃服务端预警规则并返回触发明细。"""
    hits = manager.evaluate_alerts(symbol)
    return {"triggered_count": len(hits), "triggered": hits}


@app.post("/api/v1/market/pairs/analyze")
async def analyze_pairs_spread(req: PairsAnalyzeRequest):
    """统计套利配对价差分析：计算对数 OLS 对冲比 β、R²/相关性、Ornstein-Uhlenbeck 均值回归半衰期与实时 Z-Score 交易信号。"""
    try:
        res = await manager.analyze_pairs_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/market/correlation-matrix")
async def get_correlation_matrix(req: CorrelationMatrixRequest):
    """多标的截面相关性矩阵、年化波动率、对沪深300 Beta 与夏普排行（自动发现最相关配对与最佳分散对冲标的）。"""
    try:
        res = await manager.get_correlation_matrix_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/portfolio/rebalance")
async def rebalance_portfolio(req: RebalanceRequest):
    """机构级目标权重组合再平衡引擎（支持 EQUAL_WEIGHT / INVERSE_VOL 风险平价 / ALPHA_SCORE / CUSTOM，严格遵守 A 股整手与 T+1 并按先卖后买顺序执行）。"""
    try:
        res = await manager.rebalance_portfolio_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/portfolio/optimize")
async def optimize_portfolio_route(req: PortfolioOptimizeRequest):
    """机构级 Markowitz 均值方差 / Ledoit-Wolf 收缩协方差 / 风险平价 (ERC) / 最大分散化组合优化器（含有效前沿曲线及一键再平衡目标权重）。"""
    try:
        res = await manager.optimize_portfolio_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/market/rrg")
async def get_rrg_rotation_route(req: RrgRequest):
    """机构级 RRG 相对轮动图引擎（对标沪深300/创业板等基准指数计算 JdK RS-Ratio 与 RS-Momentum 四象限轮动轨迹与方向角）。"""
    try:
        res = await manager.get_rrg_rotation_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/market/alpha-rank")
async def get_alpha_leaderboard_route(req: AlphaRankRequest):
    """横截面多因子 Alpha 量化排行榜（六大因子横截面 Z-Score 标准化打分、预设风格与自定义权重，直出 Top-K 调仓权重）。"""
    try:
        res = await manager.get_alpha_leaderboard_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== Account & Orders ====================

@app.get("/api/v1/account")
async def get_account():
    return manager.get_account_snapshot().model_dump()


@app.get("/api/v1/accounts")
async def list_sub_accounts():
    """列出所有多账户独立子组合（支持多策略/多模型隔离账本管理）。"""
    return manager.list_sub_accounts(sort_by_pnl=False).model_dump()


@app.get("/api/v1/accounts/leaderboard")
async def sub_accounts_leaderboard():
    """多账户收益与胜率排行榜（按总收益率降序排列）。"""
    return manager.list_sub_accounts(sort_by_pnl=True).model_dump()


@app.post("/api/v1/accounts")
async def create_sub_account(req: CreateSubAccountRequest):
    """创建独立隔离的模拟子账户（独立资金/持仓/成交/两融账本）。"""
    try:
        res = await manager.create_sub_account(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/accounts/{account_id}/activate")
async def activate_sub_account(account_id: str):
    """切换当前活跃交易账户（所有下单、风控、算法单与 WebSocket 推送同步切至该子账户）。"""
    try:
        res = await manager.activate_sub_account(account_id)
        return res.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/api/v1/accounts/{account_id}")
async def delete_sub_account(account_id: str):
    """删除非活跃且非默认的子账户。"""
    try:
        return await manager.delete_sub_account(account_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/account/tca")
async def get_account_tca():
    """获取机构级成交后交易成本归因报告 TCA（执行落差 IS、Maker/Taker 占比、分标的与分策略滑点/费率归因）。"""
    return manager.get_account_tca().model_dump()


@app.get("/api/v1/account/journal")
async def get_trading_journal():
    """获取机构级 FIFO 闭环交易复盘日志（逐笔回合盈亏、期望值、盈亏比、盈亏因子、最大连胜/连亏、持有时长与分标的归因）。"""
    return manager.get_trading_journal().model_dump()


@app.get("/api/v1/account/compliance-report")
async def get_compliance_report():
    """获取机构级税费对账与程序化交易合规报告（佣金/印花税/过户费/红利税/两融利息精确核对 + 撤单率/报撤比/STP拦截/风控合规评级）。"""
    return manager.get_compliance_report().model_dump()


@app.get("/api/v1/compliance/surveillance")
async def get_exchange_surveillance():
    """获取沪深交易所实时异常交易操盘监控状态（拉抬打压/虚假申报闪撤/涨跌停板撤封单/尾盘操纵/对倒/高频报撤 + 四级梯度处罚状态）。"""
    return manager.get_surveillance_status().model_dump()


@app.post("/api/v1/compliance/surveillance/config")
async def update_exchange_surveillance_config(req: SurveillanceConfigRequest):
    """配置沪深交易所实时操盘监管开关/严格模式，或提交合规整改申诉并清零风险分与停权限制。"""
    return manager.update_surveillance_config(req).model_dump()


@app.get("/api/v1/account/export/fills.csv")
async def export_fills_csv_route():
    """导出全部成交明细为 Excel 兼容 UTF-8-BOM CSV 文件。"""
    return Response(
        content=manager.get_fills_csv().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="fills_{manager.active_account_id}.csv"'},
    )


@app.get("/api/v1/account/export/journal.csv")
async def export_journal_csv_route():
    """导出 FIFO 闭环回合交易复盘日志为 Excel 兼容 UTF-8-BOM CSV 文件。"""
    return Response(
        content=manager.get_journal_csv().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="journal_{manager.active_account_id}.csv"'},
    )


@app.get("/api/v1/account/export/cashflows.csv")
async def export_cashflows_csv_route():
    """导出资金与税费流水账为 Excel 兼容 UTF-8-BOM CSV 文件。"""
    return Response(
        content=manager.get_cashflows_csv().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cashflows_{manager.active_account_id}.csv"'},
    )


@app.get("/api/v1/account/export/audit.csv")
async def export_audit_csv_route():
    """导出全链路执行与风控合规审计事件日志为 Excel 兼容 UTF-8-BOM CSV 文件。"""
    return Response(
        content=manager.get_audit_csv().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit_{manager.active_account_id}.csv"'},
    )


@app.get("/api/v1/account/margin")
async def get_margin_status():
    """获取两融账户状态（总资产、融资负债本息、融券市值、净资产、维持担保比例与 140%预警/130%强平风控状态）。"""
    return manager.get_margin_status().model_dump()


@app.get("/api/v1/margin/shorts")
async def get_short_positions():
    """获取当前账户全部融券空头负债持仓、融券冻结资金与实时空头浮盈亏。"""
    return manager.get_short_book().model_dump()


@app.post("/api/v1/margin/short-sell")
async def short_sell_margin(req: ShortSellRequest):
    """执行 A 股融券卖出（校验两融开通、提价规则 price >= last_price、担保额度，真实撮合并锁定融券卖出资金）。"""
    try:
        res = await manager.short_sell_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/margin/buy-to-cover")
async def buy_to_cover_margin(req: BuyToCoverRequest):
    """执行 A 股买券还券（走真实卖盘深度买入平空、释放对应融券冻结资金并结算精确空头盈亏）。"""
    try:
        res = await manager.buy_to_cover_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/account/margin/config")
async def configure_margin(req: MarginConfigRequest):
    """开启/关闭融资融券模式并配置最高杠杆倍数与年化融资利率（默认 8.35%）。"""
    res = await manager.configure_margin(req.enabled, req.max_leverage, req.annual_rate_pct)
    return res.model_dump()


@app.post("/api/v1/account/margin/repay")
async def repay_margin_debt(req: MarginRepayRequest):
    """使用可用资金直接偿还两融负债（先息后本）。"""
    try:
        res = await manager.repay_margin_debt(req.amount)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/account/margin/check-liquidation")
async def check_margin_liquidation(req: MarginLiquidationRequest):
    """两融 130% 强平线核查与强平模拟/执行引擎（dry_run=True 预演方案，dry_run=False 真实市价强平并偿还负债）。"""
    res = await manager.check_margin_liquidation_async(req)
    return res.model_dump()


@app.post("/api/v1/account/risk/stress-test")
async def run_portfolio_stress_test(req: StressTestRequest):
    """机构级组合风控压力测试：计算对沪深300 Beta、1日历史/参数 VaR(95%/99%) 与 CVaR、集中度 HHI、真实 L2 盘口瞬时清仓滑点及股灾情景维持担保比例冲击矩阵。"""
    res = await manager.run_portfolio_stress_test_async(shock_pcts=req.shock_pcts)
    return res.model_dump()


@app.get("/api/v1/account/portfolio-attribution")
async def get_portfolio_attribution():
    """机构级组合敞口与流动性归因诊断（多空净/总敞口、行业/市值分层/板块占比、10%ADV变现天数、T+1锁仓比与筹码/炸板持仓风控预警）。"""
    return manager.get_portfolio_attribution().model_dump()


@app.get("/api/v1/account/circuit-breaker")
async def get_circuit_breaker():
    """查询账户硬熔断器与全局紧急停止 Kill-Switch 实时状态（回撤、日亏、近60秒下单频次）。"""
    return manager.get_circuit_breaker_status().model_dump()


@app.post("/api/v1/account/circuit-breaker")
async def configure_circuit_breaker(req: CircuitBreakerConfigRequest):
    """配置或触发/解除账户级机构硬熔断护栏与全局紧急停止 Kill-Switch（触发时可自动撤单并中止算法）。"""
    res = await manager.configure_circuit_breaker_async(req)
    return res.model_dump()


@app.post("/api/v1/account/corporate-action/preview")
async def preview_corporate_action(req: CorporateActionRequest):
    """纯只读 A 股除权除息参考价、红利税与持仓摊薄成本预演（不修改账户与盘口状态）。"""
    await manager.ensure_symbol(req.symbol)
    res = manager.preview_corporate_action(
        req.symbol,
        req.cash_per_10_shares,
        req.bonus_per_10_shares,
        req.holding_period,
    )
    return res.model_dump()


@app.post("/api/v1/account/corporate-action")
async def apply_corporate_action(req: CorporateActionRequest):
    """模拟真实 A 股除权除息（现金分红按持股时长自动扣除 20%/10%/0% 股息红利税，送转股同步入账并摊薄持仓成本）。"""
    try:
        res = await manager.apply_corporate_action(
            req.symbol,
            req.cash_per_10_shares,
            req.bonus_per_10_shares,
            req.holding_period,
        )
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/account/cashflows")
async def get_cashflows(limit: int = Query(100, ge=1, le=500)):
    return {"items": [c.model_dump() for c in manager.account.cash_flows[:limit]]}


@app.post("/api/v1/account/reset")
async def reset_account(req: ResetAccountRequest):
    snap = await manager.reset_account(
        initial_cash=req.initial_cash,
        min_commission=req.min_commission,
        commission_rate=req.commission_rate,
    )
    return snap.model_dump()


@app.post("/api/v1/account/next-day")
async def advance_trading_day(
    complete_day: bool = Query(True, description="True 时在切次日前按各股主力多日画线剧本完整走完当日剩余日K，避免连点切次日出现平线"),
    start_in_auction: bool = Query(False, description="True 时次日直接落入 09:15 开盘集合竞价演练（含 09:15-09:19 假撤单诱多与昨日板型溢价）"),
):
    return await manager.advance_trading_day(complete_unfinished_day=complete_day, start_in_auction=start_in_auction)


@app.get("/api/v1/orders")
async def list_orders(active_only: bool = False, symbol: Optional[str] = None):
    sym = normalize_symbol(symbol) if symbol else None
    if sym and sym in manager.metas:
        manager._refresh_open_order_queues(sym)
    else:
        for s in manager.watchlist:
            manager._refresh_open_order_queues(s)
    orders = manager.account.get_orders(active_only=active_only, symbol=sym)
    return {"orders": [o.model_dump() for o in orders[:200]]}


@app.get("/api/v1/fills")
async def list_fills(limit: int = Query(120, ge=1, le=500)):
    return {"fills": [f.model_dump() for f in manager.account.fills[:limit]]}


@app.post("/api/v1/orders/preview")
async def preview_order(req: PlaceOrderRequest):
    try:
        await manager.ensure_symbol(req.symbol)
        return manager.preview_order(req).model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/orders")
async def place_order(req: PlaceOrderRequest):
    try:
        rec = await manager.place_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/orders/basket")
async def place_basket_order(req: BasketOrderRequest):
    """机构级多标的一篮子组合委托（支持按精确股数或目标金额自动折算 A 股整手、dry_run 全篮滑点预演、atomic_precheck 整篮原子预检与幂等防重）。"""
    try:
        res = await manager.execute_basket_order(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/orders/{order_id}/replace")
async def replace_order(order_id: str, req: ReplaceOrderRequest):
    """原子撤单改价重报（支持图表拖拽挂单线直接改价）。"""
    try:
        rec = await manager.replace_order(
            order_id,
            new_price=req.new_price,
            new_quantity=req.new_quantity,
            source=req.source,
        )
        return rec.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/v1/orders/{order_id}")
async def cancel_order(order_id: str, source: str = Query("HUMAN")):
    try:
        rec = await manager.cancel_order(order_id, source=source)
        return rec.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/v1/orders")
async def cancel_all_orders(symbol: Optional[str] = None):
    sym = normalize_symbol(symbol) if symbol else None
    cancelled = await manager.cancel_all_open_orders(symbol=sym)
    return {"cancelled_count": len(cancelled), "orders": [o.model_dump() for o in cancelled]}


# ==================== Conditional Orders & TWAP Algo Slicing ====================

@app.get("/api/v1/algo/tasks")
async def list_algo_tasks(active_only: bool = Query(False)):
    return {"tasks": [t.model_dump() for t in manager.get_algo_tasks(active_only=active_only)]}


@app.post("/api/v1/algo/conditional")
async def create_conditional_order(req: CreateConditionalOrderRequest):
    try:
        rec = await manager.create_conditional_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/twap")
async def create_twap_order(req: CreateTwapRequest):
    try:
        rec = await manager.create_twap_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/oco")
async def create_oco_order(req: CreateOcoOrderRequest):
    """创建 OCO 双向止盈止损联动卖出单（任意一侧触发时自动撤销另一侧）。"""
    try:
        recs = await manager.create_oco_order(req)
        return {"tasks": [r.model_dump() for r in recs]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/pov")
async def create_pov_order(req: CreatePovRequest):
    """创建机构级 POV（按市场新增成交量固定占比跟单）算法拆单任务。"""
    try:
        rec = await manager.create_pov_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/trailing-stop")
async def create_trailing_stop_order(req: CreateTrailingStopRequest):
    """创建移动追踪止损/止盈单（支持激活价与动态高/低水位回撤百分比）。"""
    try:
        rec = await manager.create_trailing_stop_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/sniper")
async def create_sniper_order(req: CreateSniperRequest):
    """创建机构级隐身流动性狙击单 (SNIPER)：完全不留挂单痕迹，仅当对手盘达标价位出现流动性时瞬间 LIMIT_IOC 狙击。"""
    try:
        rec = await manager.create_sniper_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/vwap")
async def create_vwap_order(req: CreateVwapRequest):
    """创建机构级 VWAP 成交量剖面拆单（支持 A股 U型 / 前重 / 后重权重）。"""
    try:
        rec = await manager.create_vwap_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/grid")
async def create_grid_order(req: CreateGridRequest):
    """创建 A 股自动化量化网格交易策略（区间内下跌跨格低吸、上涨跨格且 T+1 可卖时高抛，自动持久化）。"""
    try:
        rec = await manager.create_grid_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/pairs")
async def create_pairs_algo(req: CreatePairsAlgoRequest):
    """创建统计套利配对价差自动触发算法（实时监控双标的比价 price_a/price_b，触线自动先卖后买双腿执行）。"""
    try:
        rec = await manager.create_pairs_algo(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/board-sniper")
async def create_board_sniper(req: CreateBoardSniperRequest):
    """创建 A 股打板扫板/炸板二次回封狙击算法（SWEEP_BOARD 临近涨停缩量一键扫板 / RESEAL_SNIPER 炸板分歧转强回封打板，自动规避大面跳水）。"""
    try:
        rec = await manager.create_board_sniper_order(req)
        return rec.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/algo/evaluate")
async def evaluate_algo_tasks_now(force_twap: bool = Query(False)):
    """手动立即评估所有活跃算法单/网格单/配对触发单（适合同步回测或 LLM/RL 评测）。"""
    changed = await manager.evaluate_algo_tasks(force_twap=force_twap)
    return {"changed": changed, "tasks": [t.model_dump() for t in manager.get_algo_tasks()[:60]]}


@app.post("/api/v1/algo/simulate-schedule")
async def simulate_execution_schedule(req: ExecutionSimRequest):
    """机构级 Almgren-Chriss 事前最优拆单与执行落差 (IS) 对比模拟器：基于实时盘口深度、Kyle's Lambda 与历史波动率对比 5 大算法预期冲击与时机风险。"""
    try:
        res = await manager.simulate_execution_schedule_async(req)
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/security/status")
async def get_security_status():
    """查看可选 API Key 鉴权与令牌桶限流中间件的当前启用状态与拦截计数。"""
    return security_gate.status()


@app.delete("/api/v1/algo/tasks/{task_id}")
async def cancel_algo_task(task_id: str):
    try:
        rec = await manager.cancel_algo_task(task_id)
        return rec.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.patch("/api/v1/algo/tasks/{task_id}")
async def modify_algo_task(task_id: str, req: ModifyAlgoTaskRequest):
    """修改活跃条件单 / OCO止盈止损 / 移动止损的触发价（支持 K 线图上直接拖拽改价，内置 OCO 止盈>止损校验）。"""
    try:
        rec = await manager.modify_algo_task(task_id, req)
        return rec.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== AI / Model Trading Interface ====================

@app.get("/api/v1/agent/tools")
async def agent_tools():
    """Return OpenAI / Gemini Function Calling tool definitions + endpoint guide."""
    return {
        "protocol": "openai_function_calling_v1",
        "execute_endpoint": "/api/v1/agent/execute",
        "observation_endpoint": "/api/v1/agent/observation/{symbol}",
        "ws_stream_endpoint": "/ws/stream",
        "tools": get_llm_tool_schemas(),
    }


@app.get("/api/v1/agent/observation/{symbol}")
async def agent_observation(symbol: str):
    try:
        meta = await manager.ensure_symbol(symbol)
        return build_agent_observation(manager, meta.symbol)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/agent/execute")
async def agent_execute(req: AgentExecuteRequest):
    try:
        result = await dispatch_agent_tool(manager, req.tool_name, req.arguments, model_id=req.model_id)
        return {"ok": True, "tool_name": req.tool_name, "model_id": req.model_id, "result": result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/agent/logs")
async def agent_logs(limit: int = Query(80, ge=1, le=300)):
    return {
        "demo_bot_enabled": manager.demo_bot_enabled,
        "demo_bot_symbol": manager.demo_bot_symbol,
        "logs": [m.model_dump() for m in manager.account.model_logs[:limit]],
    }


@app.post("/api/v1/agent/demo-bot")
async def toggle_demo_bot(req: DemoBotToggleRequest):
    if req.enabled:
        await manager.toggle_arena_bot("lob_mm", True, symbol=req.symbol)
    else:
        await manager.toggle_arena_bot("all", False, symbol=req.symbol)
    return {"demo_bot_enabled": manager.demo_bot_enabled, "demo_bot_symbol": manager.demo_bot_symbol}


# ==================== Multi-Strategy AI Bot Arena ====================

@app.get("/api/v1/arena/status")
async def get_arena_status():
    """获取多策略 AI 模型竞技场实时排行榜（我方人工账户 vs 6大AI策略独立账本）。"""
    return manager.get_arena_status().model_dump()


@app.post("/api/v1/arena/toggle")
async def toggle_arena_bot(req: ArenaToggleRequest):
    """启停单个或全部 AI 竞技策略机器人（支持 lob_mm / hotmoney_mom / value_meanrev / microprice_mm / hot_board_relay / mainforce_shadow / all）。"""
    try:
        snap = await manager.toggle_arena_bot(req.bot_id, req.enabled, symbol=req.symbol)
        return snap.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/arena/config")
async def configure_arena_bot(req: ArenaBotConfigRequest):
    """实时调节指定 AI 竞技策略的下单激进度 (0.3x–2.5x)、单标的最大仓位上限 (%) 与锁定目标标的。"""
    try:
        snap = await manager.configure_arena_bot(
            bot_id=req.bot_id,
            aggressiveness=req.aggressiveness,
            max_position_pct=req.max_position_pct,
            focus_symbol=req.focus_symbol,
        )
        return snap.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/arena/reset")
async def reset_arena(bot_id: Optional[str] = Query(None)):
    """重置指定或全部 AI 竞技机器人的独立模拟账本至 ¥100万。"""
    try:
        snap = await manager.reset_arena(bot_id=bot_id)
        return snap.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/arena/step")
async def step_arena():
    """手动触发所有已启用 AI 竞技策略立即执行一轮真实盘口决策（适合即时观摩或同步评测）。"""
    snap = await manager.step_arena_once()
    return snap.model_dump()


@app.get("/api/v1/arena/history")
async def get_arena_history():
    """获取多策略 AI 竞技场各策略（含人工账户与 6 大 AI 策略）历史净值对比曲线。"""
    return manager.get_arena_history().model_dump()


# ==================== Historical K-Line Strategy Backtest Lab ====================

@app.post("/api/v1/backtest/run")
async def run_backtest(req: BacktestRequest):
    """基于真实历史 A 股 K 线运行策略回测（支持 6 大策略、自定义超参/止盈止损、严格 T+1、整手、真实佣金印花税与 Sortino/Calmar 指标）。"""
    try:
        meta = await manager.ensure_symbol(req.symbol)
        bars = await manager.get_klines_async(meta.symbol, period=req.period)
        res = run_kline_backtest(
            bars,
            name=meta.name,
            req=req.model_copy(update={"symbol": meta.symbol}),
            fee_config=manager.account.fee_config,
        )
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/backtest/optimize")
async def optimize_backtest(req: BacktestOptimizeRequest):
    """量化参数网格寻优：在真实历史 K 线上穷举最多 64 组策略参数并按夏普/索提诺/卡玛/收益排名。"""
    try:
        meta = await manager.ensure_symbol(req.symbol)
        bars = await manager.get_klines_async(meta.symbol, period=req.period)
        res = run_parameter_optimization(
            bars,
            name=meta.name,
            req=req.model_copy(update={"symbol": meta.symbol}),
            fee_config=manager.account.fee_config,
        )
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/backtest/portfolio")
async def portfolio_backtest(req: PortfolioBacktestRequest):
    """多标的组合历史回测：并行拉取多只 A 股真实历史 K 线并按公共交易日精确对齐，输出组合净值曲线、各子仓业绩与两两相关性矩阵。"""
    import asyncio

    try:
        norm_syms: list[str] = []
        names_map: dict[str, str] = {}
        for raw in req.symbols:
            meta = await manager.ensure_symbol(raw)
            if meta.symbol not in norm_syms:
                norm_syms.append(meta.symbol)
                names_map[meta.symbol] = meta.name
        bar_lists = await asyncio.gather(*(manager.get_klines_async(s, period=req.period) for s in norm_syms))
        bars_map = {s: bl for s, bl in zip(norm_syms, bar_lists) if len(bl) >= 25}
        res = run_portfolio_backtest(
            bars_by_symbol=bars_map,
            names_by_symbol=names_map,
            req=req.model_copy(update={"symbols": list(bars_map.keys())}),
            fee_config=manager.account.fee_config,
        )
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/backtest/walk-forward")
async def walk_forward_backtest(req: WalkForwardRequest):
    """机构级 Walk-Forward 滚动样本外检验：每折严格样本内寻优 + 样本外前瞻评估，输出 WFE 效率比与过拟合衰减评级。"""
    try:
        meta = await manager.ensure_symbol(req.symbol)
        bars = await manager.get_klines_async(meta.symbol, period=req.period)
        res = run_walk_forward_validation(
            bars,
            name=meta.name,
            req=req.model_copy(update={"symbol": meta.symbol}),
            fee_config=manager.account.fee_config,
        )
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/backtest/monte-carlo")
async def monte_carlo_backtest(req: MonteCarloRequest):
    """蒙特卡洛 Bootstrap 交易序列重抽样：模拟 N 条随机净值路径，输出 P5/P50/P95 终值区间、尾部最大回撤、盈利概率与破产概率。"""
    try:
        meta = await manager.ensure_symbol(req.symbol)
        bars = await manager.get_klines_async(meta.symbol, period=req.period)
        res = run_monte_carlo_simulation(
            bars,
            name=meta.name,
            req=req.model_copy(update={"symbol": meta.symbol}),
            fee_config=manager.account.fee_config,
        )
        return res.model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== Webhooks, Audit Trail & Telemetry Metrics ====================

@app.post("/api/v1/webhooks")
async def register_webhook(req: WebhookCreateRequest):
    """注册异步事件回调 Webhook（支持 HMAC-SHA256 签名头 X-THS-Signature，订阅成交/拒单/风控/STP/算法触发/两融预警）。"""
    rec = manager.hub.register_webhook(req)
    return rec.model_dump()


@app.get("/api/v1/webhooks")
async def list_webhooks():
    """查看所有已注册 Webhook 配置与投递统计。"""
    return {"webhooks": [w.model_dump() for w in manager.hub.list_webhooks()]}


@app.delete("/api/v1/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: str):
    """删除已注册的 Webhook。"""
    if not manager.hub.delete_webhook(webhook_id):
        raise HTTPException(status_code=404, detail=f"未找到 Webhook: {webhook_id}")
    return {"deleted": webhook_id}


@app.get("/api/v1/webhooks/deliveries")
async def list_webhook_deliveries(limit: int = Query(50, ge=1, le=200)):
    """查询最近 Webhook 异步投递记录（含 HTTP 状态码与耗时 ms）。"""
    return {"deliveries": [d.model_dump() for d in manager.hub.list_deliveries(limit=limit)]}


@app.get("/api/v1/audit/events")
async def list_audit_events(
    event_type: Optional[str] = Query(None),
    symbol: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    limit: int = Query(60, ge=1, le=200),
):
    """查询结构化执行与风控审计事件流（成交、拒单、STP防对倒、风控熔断、两融预警、除权除息等）。"""
    sym = normalize_symbol(symbol) if symbol else None
    evs = manager.hub.list_audit_events(event_type=event_type, symbol=sym, severity=severity, limit=limit)
    return {"events": [e.model_dump() for e in evs]}


@app.get("/api/v1/metrics")
async def get_system_metrics():
    """获取撮合引擎实时运行遥测指标（运行时长、撮合步数、委托/成交/STP 统计、WS 订阅数、缓存命中与 Webhook 投递统计）。"""
    return manager.get_system_metrics().model_dump()


# ==================== L2 Market Recorder & Deterministic Tick Replay ====================

@app.get("/api/v1/replay/status")
async def get_recording_status():
    """查看当前 L2 行情录制状态。"""
    return manager.recorder.status().model_dump()


@app.post("/api/v1/replay/record/start")
async def start_recording(req: RecordingStartRequest):
    """开启高保真十档 L2 盘口与逐笔成交流录制（支持 source_mode=SIM/LIVE，JSONL 帧归档可注入仿真盘回放撮合）。"""
    st = await manager.start_recording(req)
    return st.model_dump()


@app.post("/api/v1/live/record/start")
async def start_live_market_recording(req: Optional[RecordingStartRequest] = None):
    """一键直录正在运行的真实 A 股实盘五档盘口与逐笔流（即使当前在仿真模式也同步录盘，录完即可无缝回放撮合）。"""
    base = req or RecordingStartRequest()
    st = await manager.start_recording(base.model_copy(update={"source_mode": "LIVE"}))
    return st.model_dump()


@app.post("/api/v1/live/record/stop")
async def stop_live_market_recording():
    """停止实盘五档录盘并落盘归档，返回可回放的 session_id 与帧数。"""
    summary = manager.stop_recording()
    if summary is None:
        raise HTTPException(status_code=400, detail="当前未处于录制状态")
    return summary.model_dump()


@app.post("/api/v1/replay/record/stop")
async def stop_recording():
    """停止录制并落盘归档，返回会话摘要（帧数/时长/字节数）。"""
    summary = manager.stop_recording()
    if summary is None:
        raise HTTPException(status_code=400, detail="当前未处于录制状态")
    return summary.model_dump()


@app.get("/api/v1/replay/sessions")
async def list_replay_sessions():
    """列出所有已归档的 L2 行情回放会话。"""
    return {"sessions": [s.model_dump() for s in manager.recorder.list_sessions()]}


@app.get("/api/v1/replay/sessions/{session_id}")
async def get_replay_session(session_id: str, sample_limit: int = Query(10, ge=1, le=200)):
    """查看指定录制会话的元数据与抽样 L2 帧数据。"""
    try:
        meta, frames = manager.recorder.load_session(session_id)
        return {"session": meta.model_dump(), "frames": frames[:sample_limit]}
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/api/v1/replay/sessions/{session_id}")
async def delete_replay_session(session_id: str):
    """删除指定 L2 行情录制会话。"""
    if not manager.recorder.delete_session(session_id):
        raise HTTPException(status_code=404, detail=f"未找到回放会话: {session_id}")
    return {"deleted": session_id}


@app.post("/api/v1/replay/sessions/{session_id}/step")
async def step_replay_session(session_id: str, req: ReplayStepRequest):
    """确定性推进 N 帧已录制的十档 L2 盘口与逐笔成交至仿真撮合引擎（支持 reset 重播）。"""
    try:
        res = await manager.step_replay(session_id, req)
        return res.model_dump()
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ==================== Real-Time WebSocket Stream ====================

@app.websocket("/ws/stream")
async def websocket_stream(ws: WebSocket):
    await ws.accept()

    async def send_frame(payload: dict[str, Any]) -> None:
        await ws.send_json(payload)

    manager.subscribe_ws(send_frame)
    try:
        # Push full initial bootstrap snapshot immediately
        sym = manager.active_symbol
        await ws.send_json({
            "type": "init",
            "status": manager.get_system_status(),
            "watchlist": manager.get_watchlist_summary(),
            "indices": list(manager.indices.values()),
            "orderbook": manager.get_orderbook(sym).model_dump(),
            "ticks": [t.model_dump() for t in manager.get_ticks(sym, limit=60)],
            "intraday": [p.model_dump() for p in manager.get_intraday(sym)],
            "account": manager.get_account_snapshot().model_dump(),
            "orders": [o.model_dump() for o in manager.account.get_orders()[:120]],
            "fills": [f.model_dump() for f in manager.account.fills[:120]],
            "model_logs": [m.model_dump() for m in manager.account.model_logs[:80]],
            "algo_tasks": [t.model_dump() for t in manager.get_algo_tasks()[:60]],
            "arena": manager.get_arena_status().model_dump(),
        })

        while True:
            msg = await ws.receive_json()
            action = msg.get("action")
            if action == "subscribe" and msg.get("symbol"):
                try:
                    meta = await manager.ensure_symbol(msg["symbol"])
                    manager.update_ws_symbol(send_frame, meta.symbol)
                    manager.set_active_symbol(meta.symbol)
                    await ws.send_json({
                        "type": "symbol_switched",
                        "active_symbol": meta.symbol,
                        "orderbook": manager.get_orderbook(meta.symbol).model_dump(),
                        "ticks": [t.model_dump() for t in manager.get_ticks(meta.symbol, limit=60)],
                        "intraday": [p.model_dump() for p in manager.get_intraday(meta.symbol)],
                    })
                except Exception as e:
                    await ws.send_json({"type": "error", "message": str(e)})
            elif action == "set_channels":
                active_ch = manager.update_ws_channels(send_frame, msg.get("channels"))
                await ws.send_json({"type": "channels_updated", "channels": active_ch})
            elif action == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        manager.unsubscribe_ws(send_frame)


# ==================== Static Frontend Serving ====================

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", include_in_schema=False)
    async def serve_root():
        return FileResponse(str(FRONTEND_DIST / "index.html"))

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith(("api/", "ws/", "docs", "openapi.json", "redoc")):
            raise HTTPException(status_code=404, detail="Not Found")
        target = FRONTEND_DIST / full_path
        if target.is_file():
            return FileResponse(str(target))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
