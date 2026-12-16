import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: long-running market-dynamics checks (set RUN_SLOW=1)")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("RUN_SLOW") == "1":
        return
    skip = pytest.mark.skip(reason="slow; set RUN_SLOW=1 to run")
    for it in items:
        if "slow" in it.keywords:
            it.add_marker(skip)


@pytest.fixture
def engine_factory():
    from simcore.engine import SimEngine

    def make(symbols=("sz000001",), seed=7, cash=1_000_000.0):
        return SimEngine(state_file=None, load_state=False, symbols=list(symbols), seed=seed, user_cash=cash)
    return make
