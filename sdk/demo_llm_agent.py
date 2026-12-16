"""
示例：接入外部 AI 模型 / 流动性感知拆单策略到 THS-Sim 模拟盘。
运行前请先启动模拟盘服务：`python run.py`
"""
from __future__ import annotations

import json
import time
from sdk.sim_client import ThsSimClient


def run_liquidity_aware_demo(symbol: str = "sh600519", target_shares: int = 5000) -> None:
    with ThsSimClient(base_url="http://127.0.0.1:8765", model_id="liquidity-twap-agent") as client:
        obs = client.get_observation(symbol)
        print("=== 模型观测摘要 ===")
        print(obs["summary_text"])

        ob = obs["orderbook"]
        asks = ob["asks"]
        if not asks:
            print("当前卖盘为空（可能已涨停封板），无法直接扫货！")
            return

        # 1. 先做下单前流动性预检：看看一口气买 target_shares 会发生什么
        preview = client.preview_order(
            symbol=symbol,
            side="BUY",
            quantity=target_shares,
            order_type="BEST_5_IOC",
        )
        print("\n=== 下单前流动性预检 (五档即成剩撤) ===")
        print(json.dumps({
            "requested_qty": preview["requested_qty"],
            "available_opposing_qty": preview["available_opposing_qty"],
            "immediate_fill_qty": preview["immediate_fill_qty"],
            "cancelled_qty": preview["cancelled_qty"],
            "est_avg_fill_price": preview["est_avg_fill_price"],
            "est_slippage_bps": preview["est_slippage_bps"],
            "warning": preview["liquidity_warning"],
        }, ensure_ascii=False, indent=2))

        # 2. 按卖一实际挂单量分批拆单吃单，避免扫穿盘口或买不进
        filled_total = 0
        for round_idx in range(3):
            if filled_total >= target_shares:
                break
            cur_ob = client.get_orderbook(symbol)
            if not cur_ob["asks"]:
                print(f"[第{round_idx+1}轮] 卖盘枯竭，停止买入")
                break
            ask1 = cur_ob["asks"][0]
            # 最多吃卖一挂单量的 80%，至少 100 股
            slice_qty = max(100, min(target_shares - filled_total, (int(ask1["volume"] * 0.8) // 100) * 100))
            order = client.place_order(
                symbol=symbol,
                side="BUY",
                quantity=slice_qty,
                price=ask1["price"],
                order_type="LIMIT_IOC",
                reason=f"拆单第{round_idx+1}批：卖一仅{ask1['lots']}手，温和吃单{slice_qty // 100}手控制滑点",
            )
            filled_total += order["filled_quantity"]
            print(
                f"[第{round_idx+1}轮] 委托 {slice_qty}股 @ ¥{ask1['price']:.2f} -> "
                f"实际成交 {order['filled_quantity']}股，滑点 {order['slippage_bps']}bps | {order['liquidity_note']}"
            )
            time.sleep(1.0)


if __name__ == "__main__":
    run_liquidity_aware_demo()
