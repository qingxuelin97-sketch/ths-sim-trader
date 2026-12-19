"""FastAPI server: REST + WebSocket for the THS-style terminal and for model/agent trading."""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import rules as R
from . import views as V
from .engine import SimEngine

STATIC = Path(__file__).resolve().parent / "static"


class OrderReq(BaseModel):
    role: Optional[str] = None
    symbol: str
    side: str                      # BUY / SELL
    type: str = "LIMIT"            # LIMIT / CP_BEST / OWN_BEST / IOC / B5_IOC / B5_TL / FOK
    price: Optional[float] = None
    qty: int


class CancelReq(BaseModel):
    oid: int


class CancelAllReq(BaseModel):
    symbol: Optional[str] = None


class SymReq(BaseModel):
    symbol: str


class WatchReq(BaseModel):
    symbol: str
    action: str = "add"            # add / remove


class ControlReq(BaseModel):
    action: str                    # pause / resume / speed / next_day / auto_next_day / reset_account / run_to_close
    value: Optional[float] = None


def create_app(engine: Optional[SimEngine] = None, run_loop: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        eng()
        task = asyncio.create_task(loop()) if run_loop else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            eng().save()

    app = FastAPI(title="THS-Sim v2 · A股高拟真模拟交易", version="2.0.0", lifespan=lifespan)
    state: dict[str, Any] = {"eng": engine}
    clients: dict[WebSocket, dict[str, Any]] = {}

    def eng() -> SimEngine:
        e = state["eng"]
        if e is None:
            e = SimEngine()
            state["eng"] = e
        return e

    def sym_or_404(sym: str) -> str:
        try:
            s = R.normalize_symbol(sym)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        e = eng()
        if s not in e.markets:
            # 全市场任意一只：切到完整撮合模拟（从全市场层当前状态接着走）
            if e.ensure_l1(s) is None:
                raise HTTPException(404, "该股票不在模拟股票池中")
        return s

    async def loop() -> None:
        last = time.perf_counter()
        last_push = 0.0
        while True:
            await asyncio.sleep(0.1)
            now = time.perf_counter()
            dt = min(1.0, now - last)
            last = now
            try:
                eng().tick_realtime(dt)
            except Exception as exc:          # keep serving even if a step fails
                print("engine error:", repr(exc))
            if now - last_push >= 0.5 and clients:
                last_push = now
                await push_all()

    async def push_all() -> None:
        e = eng()
        st = V.status(e)
        brd = V.breadth(e)
        dead = []
        for ws, sub in list(clients.items()):
            try:
                sym = sub.get("symbol") or next(iter(e.markets))
                if sym not in e.markets:
                    e.ensure_l1(sym)
                msg = {"type": "frame", "status": st, "quote": V.book_l2(e, sym), "ticks": V.ticks(e, sym, 40),
                       "minute_tail": V.minute(e, sym)["points"][-3:], "account": V.account(e),
                       "list": V.stock_list(e), "events": list(e.user_events)[-10:], "breadth": brd}
                await ws.send_text(json.dumps(msg, ensure_ascii=False))
            except Exception:
                dead.append(ws)
        for ws in dead:
            clients.pop(ws, None)

    # ------------------------------------------------------------------ market
    @app.get("/api/status")
    async def api_status() -> dict:
        return V.status(eng())

    @app.get("/api/stocks")
    async def api_stocks() -> list:
        return V.stock_list(eng())

    @app.get("/api/quote/{sym}")
    async def api_quote(sym: str) -> dict:
        return V.quote(eng(), sym_or_404(sym), 5)

    @app.get("/api/book/{sym}")
    async def api_book(sym: str) -> dict:
        return V.book_l2(eng(), sym_or_404(sym))

    @app.get("/api/ticks/{sym}")
    async def api_ticks(sym: str, n: int = 100) -> list:
        return V.ticks(eng(), sym_or_404(sym), max(1, min(1000, n)))

    @app.get("/api/minute/{sym}")
    async def api_minute(sym: str) -> dict:
        return V.minute(eng(), sym_or_404(sym))

    @app.get("/api/kline/{sym}")
    async def api_kline(sym: str, limit: int = 300, period: str = "day") -> list:
        if period not in ("day", "week", "month", "quarter", "year", "1m", "5m", "15m", "30m", "60m"):
            raise HTTPException(400, "period 只能是 1m/5m/15m/30m/60m/day/week/month/quarter/year")
        return V.kline(eng(), sym_or_404(sym), max(10, min(1000, limit)), period)

    # ------------------------------------------------------------ whole market (v4)
    @app.get("/api/market/table")
    async def api_market_table(board: str = "all", sort: str = "pct", desc: int = 1, offset: int = 0,
                               limit: int = 100) -> dict:
        return V.market_table(eng(), board, sort, bool(desc), offset, limit)

    @app.get("/api/search")
    async def api_search(q: str = "", limit: int = 10) -> list:
        return V.search(eng(), q, max(1, min(50, limit)))

    @app.get("/api/breadth")
    async def api_breadth() -> dict:
        return V.breadth(eng())

    @app.get("/api/watchlist")
    async def api_watchlist() -> list:
        return eng().watchlist

    @app.post("/api/watchlist")
    async def api_watchlist_edit(req: WatchReq) -> list:
        s = sym_or_404(req.symbol) if req.action == "add" else R.normalize_symbol(req.symbol)
        return eng().watch(s, req.action)

    @app.post("/api/focus")
    async def api_focus(req: SymReq) -> dict:
        return V.book_l2(eng(), sym_or_404(req.symbol))

    @app.get("/api/minute5/{sym}")
    async def api_minute5(sym: str) -> dict:
        return V.minute5(eng(), sym_or_404(sym))

    @app.get("/api/chips/{sym}")
    async def api_chips(sym: str) -> dict:
        return V.chips(eng(), sym_or_404(sym))

    @app.get("/api/profile/{sym}")
    async def api_profile(sym: str) -> dict:
        return V.profile(eng(), sym_or_404(sym))

    @app.get("/api/flow/{sym}")
    async def api_flow(sym: str) -> dict:
        return V.flow(eng(), sym_or_404(sym))

    @app.get("/api/news")
    async def api_news(symbol: Optional[str] = None) -> list:
        return V.news(eng(), sym_or_404(symbol) if symbol else None)

    @app.get("/api/regulation")
    async def api_regulation() -> dict:
        return V.regulation(eng())

    # ----------------------------------------------------------------- trading
    @app.get("/api/account")
    async def api_account() -> dict:
        return V.account(eng())

    @app.get("/api/orders")
    async def api_orders(all: bool = False) -> list:
        return V.orders(eng(), today_only=not all)

    @app.get("/api/fills")
    async def api_fills() -> list:
        return list(reversed(eng().user_fills[-300:]))

    @app.post("/api/order")
    async def api_order(req: OrderReq) -> JSONResponse:
        if req.role and req.role != eng().active_role:
            return JSONResponse({"ok": False, "err": "账户已切换，请重新确认委托"}, status_code=409)
        r = eng().place_order(req.symbol, req.side, req.type, req.price, req.qty)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    @app.post("/api/cancel")
    async def api_cancel(req: CancelReq) -> JSONResponse:
        r = eng().cancel_order(req.oid)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    @app.post("/api/cancel_all")
    async def api_cancel_all(req: CancelAllReq) -> dict:
        e = eng()
        n = 0
        for o in list(e.user_orders.values()):
            if o["status"] in ("已报", "部成", "暂存") and (req.symbol is None or o["symbol"] == req.symbol):
                if e.cancel_order(o["oid"]).get("ok"):
                    n += 1
        return {"ok": True, "cancelled": n}

    @app.post("/api/control")
    async def api_control(req: ControlReq) -> dict:
        e = eng()
        a = req.action
        if a == "pause":
            e.paused = True
            e.cancel_fast_forward()
        elif a == "resume":
            e.paused = False
        elif a == "speed":
            e.speed = max(0.25, min(60.0, float(req.value or 1.0)))
        elif a == "next_day":
            # 收盘前点「下一交易日」：先快进到收盘（不阻塞界面），收盘后自动开下一个交易日
            e.start_fast_forward(R.DAY_END, then="next_day")
        elif a == "jump_open":
            e.jump_to_open(4.0)
        elif a == "run_to_close":
            e.start_fast_forward(R.DAY_END)
        elif a == "auto_next_day":
            e.auto_next_day = bool(req.value)
        elif a == "save":
            if e.state_file is None:
                raise HTTPException(400, "当前服务未配置存档位置")
            try:
                e.save()
            except OSError as exc:
                raise HTTPException(500, "写入存档失败，请检查磁盘空间和权限") from exc
        elif a == "reset_account":
            e.reset()
            state["eng"] = SimEngine(load_state=False)
            state["eng"].jump_to_open(4.0)
        else:
            raise HTTPException(400, "未知操作")
        return V.status(state["eng"])

    # ------------------------------------------------------------- workbench (roles/deriv/funding/quant/guide)
    @app.get("/api/workbench")
    async def api_workbench(symbol: Optional[str] = None) -> dict:
        sym = sym_or_404(symbol) if symbol else None
        return V.workbench(eng(), sym)

    @app.post("/api/role/select")
    async def api_role_select(body: dict[str, Any]) -> JSONResponse:
        tier = body.get("tier")
        r = eng().select_role(
            str(body.get("role_id", "main_force")),
            None if tier in (None, "") else int(tier),
            body.get("custom_cash"),
            bool(body.get("quick_deploy", False)),
            bool(body.get("reset", False)),
        )
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    # ------------------------------------------------------------- shared dispatcher (also used by the browser build)
    @app.get("/api/x/{method}")
    @app.post("/api/x/{method}")
    async def api_x(method: str, request: Request) -> JSONResponse:
        from . import api as API
        args: dict[str, Any] = dict(request.query_params)
        if method in ("arena", "agent"):
            if request.method == "GET":
                read = ("status", "history") if method == "arena" else ("tools", "observation", "logs")
                if args.get("action", read[0]) not in read:
                    raise HTTPException(405, "改变竞技场状态或执行工具须使用 POST")
            else:
                if args:
                    raise HTTPException(400, "请把操作和参数放在同一份 JSON 请求体中")
                args = await _paper_body(request)
            return _paper(method, args)
        if method in ("trainer", "alerts") and request.method != "POST" and str(args.get("action", "status")).lower() not in ("status", "list", "history"):
            raise HTTPException(405, "修改操作须使用 POST")
        if request.method == "POST":
            try:
                body = await request.json()
                if isinstance(body, dict):
                    args.update(body)
            except Exception:
                pass
        try:
            res = API.call(eng(), method, args)
        except ValueError as exc:
            msg = str(exc)
            return JSONResponse({"ok": False, "err": msg}, status_code=404 if msg.startswith("未知接口") else 400)
        return JSONResponse(res)

    # Keep the existing SDK's arena and function-calling paths. Both entry
    # points share one dispatcher and the same in-memory simulation.
    async def _paper_body(request: Request) -> dict[str, Any]:
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "请使用 application/json")
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(400, "JSON 请求体无效") from None
        if not isinstance(data, dict):
            raise HTTPException(400, "请求体必须是 JSON 对象")
        return data

    def _paper(method: str, args: dict[str, Any]) -> JSONResponse:
        from . import api as API
        try:
            return JSONResponse(API.call(eng(), method, args))
        except ValueError as exc:
            return JSONResponse({"ok": False, "err": str(exc)}, status_code=400)

    @app.get("/api/v1/arena/status")
    async def arena_status():
        return _paper("arena", {"action": "status"})

    @app.get("/api/v1/arena/history")
    async def arena_history():
        return _paper("arena", {"action": "history"})

    @app.post("/api/v1/arena/toggle")
    async def arena_toggle(request: Request):
        args = await _paper_body(request)
        return _paper("arena", {**args, "action": "toggle"})

    @app.post("/api/v1/arena/config")
    async def arena_config(request: Request):
        args = await _paper_body(request)
        return _paper("arena", {**args, "action": "config"})

    @app.post("/api/v1/arena/step")
    async def arena_step():
        return _paper("arena", {"action": "step"})

    @app.post("/api/v1/arena/reset")
    async def arena_reset(request: Request, bot_id: Optional[str] = None):
        data = await _paper_body(request) if await request.body() else {}
        if bot_id and "bot_id" in data and data["bot_id"] != bot_id:
            raise HTTPException(400, "重置目标不一致")
        return _paper("arena", {"action": "reset", "bot_id": bot_id or data.get("bot_id", "all")})

    @app.get("/api/v1/agent/tools")
    async def agent_tools(model_id: Optional[str] = None):
        return _paper("agent", {"action": "tools", "model_id": model_id})

    @app.get("/api/v1/agent/observation/{symbol}")
    async def agent_observation(symbol: str):
        return _paper("agent", {"action": "observation", "symbol": symbol})

    @app.get("/api/v1/agent/logs")
    async def agent_logs(limit: int = 80):
        return _paper("agent", {"action": "logs", "limit": limit})

    @app.post("/api/v1/agent/execute")
    async def agent_execute(request: Request):
        args = await _paper_body(request)
        return _paper("agent", {**args, "action": "execute"})

    @app.post("/api/deriv/action")
    async def api_deriv_action(body: dict[str, Any]) -> JSONResponse:
        r = eng().deriv_action(str(body.get("action", "")), body)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    @app.post("/api/funding/action")
    async def api_funding_action(body: dict[str, Any]) -> JSONResponse:
        r = eng().funding_action(str(body.get("action", "")), body)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    @app.post("/api/quant/action")
    async def api_quant_action(body: dict[str, Any]) -> JSONResponse:
        r = eng().quant_action(str(body.get("action", "")), body)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    @app.post("/api/mm/action")
    async def api_mm_action(body: dict[str, Any]) -> JSONResponse:
        r = eng().mm_action(str(body.get("action", "")), body)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    @app.post("/api/guide/action")
    async def api_guide_action(body: dict[str, Any]) -> JSONResponse:
        r = eng().guide_action(str(body.get("action", "")), body)
        return JSONResponse(r, status_code=200 if r.get("ok") else 400)

    # ------------------------------------------------------------- websocket
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        clients[ws] = {"symbol": None}
        try:
            while True:
                txt = await ws.receive_text()
                try:
                    msg = json.loads(txt)
                except ValueError:
                    continue
                if "sub" in msg:
                    try:
                        clients[ws]["symbol"] = sym_or_404(msg["sub"])
                    except HTTPException:
                        pass
        except WebSocketDisconnect:
            clients.pop(ws, None)
        except Exception:
            clients.pop(ws, None)

    # ----------------------------------------------------------------- static
    if STATIC.exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets") if (STATIC / "assets").exists() else None

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(STATIC / "index.html")

    return app


app = create_app()
