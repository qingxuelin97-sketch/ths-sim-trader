"""THS-Sim v2 launcher: evidence-based A-share market simulator + THS-style terminal."""
from __future__ import annotations

import uvicorn


def main() -> None:
    print("=" * 64)
    print("  THS-Sim v2  A股高拟真模拟交易（虚拟资金）")
    print("  交易终端 : http://127.0.0.1:8765")
    print("  API 文档 : http://127.0.0.1:8765/docs")
    print("  旧版本   : python run_legacy.py  (端口 8765，二者不要同时运行)")
    print("=" * 64)
    uvicorn.run("simcore.server:app", host="127.0.0.1", port=8765, reload=False, log_level="warning")


if __name__ == "__main__":
    main()
