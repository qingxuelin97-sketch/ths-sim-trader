"""Legacy (v1) launcher — the previous design, kept for reference. Use run.py for v2."""
from __future__ import annotations

import uvicorn


def main() -> None:
    print("=" * 64)
    print("  THS-Sim 高拟真 A 股盘口撮合模拟盘 & 模型交易终端")
    print("  Web 交易终端 : http://127.0.0.1:8765")
    print("  模型 API 文档: http://127.0.0.1:8765/docs")
    print("  LLM Tool 接口: http://127.0.0.1:8765/api/v1/agent/tools")
    print("=" * 64)
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8765, reload=False, log_level="info")


if __name__ == "__main__":
    main()
