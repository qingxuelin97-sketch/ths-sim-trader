from __future__ import annotations

import json
import os
from pathlib import Path
import time
import uuid
from typing import Any, Optional

from backend.models import (
    OrderBookSnapshot,
    RecordingSessionSummary,
    RecordingStatusResponse,
    TickTrade,
)


class MarketRecorder:
    """
    High-Fidelity Level-2 Orderbook & Tick Tape Recorder + Deterministic Replay Store.
    Captures compact 10-level L2 book snapshots + incremental tick deltas into JSONL files
    (and in-memory buffers when disk persistence is disabled during tests).
    """

    def __init__(self, recordings_dir: Optional[Path] = None) -> None:
        self.recordings_dir = recordings_dir
        self.active: bool = False
        self.active_session_id: Optional[str] = None
        self.active_symbols: set[str] = set()
        self.active_note: str = ""
        self.active_source_mode: str = "SIM"
        self.active_started_at: float = 0.0
        self.active_max_frames: int = 2000
        self._active_frames: list[dict[str, Any]] = []
        self._last_tick_seq: dict[str, int] = {}

        # In-memory index (always populated for active/recent sessions; backed by disk when recordings_dir is set)
        self._mem_sessions: dict[str, tuple[RecordingSessionSummary, list[dict[str, Any]]]] = {}
        self._replay_cursors: dict[str, int] = {}

    def status(self) -> RecordingStatusResponse:
        return RecordingStatusResponse(
            active=self.active,
            session_id=self.active_session_id,
            symbols=sorted(self.active_symbols),
            frame_count=len(self._active_frames),
            max_frames=self.active_max_frames,
            started_at=self.active_started_at if self.active else None,
            note=self.active_note,
            source_mode=self.active_source_mode,
        )

    def start(
        self,
        symbols: list[str],
        note: str = "",
        max_frames: int = 2000,
        source_mode: str = "SIM",
    ) -> RecordingStatusResponse:
        if self.active:
            self.stop()
        sid = f"REC-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:5].upper()}"
        self.active = True
        self.active_session_id = sid
        self.active_symbols = set(symbols)
        self.active_note = note
        self.active_source_mode = "LIVE" if str(source_mode).upper() == "LIVE" else "SIM"
        self.active_started_at = time.time()
        self.active_max_frames = max(10, min(20_000, int(max_frames)))
        self._active_frames = []
        self._last_tick_seq = {}
        return self.status()

    def capture_frame(self, snap: OrderBookSnapshot, ticks: list[TickTrade]) -> bool:
        """Capture one L2 snapshot + delta ticks for a watched symbol."""
        if not self.active:
            return False
        if self.active_symbols and snap.symbol not in self.active_symbols:
            return False

        last_seen = self._last_tick_seq.get(snap.symbol, -1)
        new_ticks = [t for t in reversed(ticks) if t.seq > last_seen]
        if new_ticks:
            self._last_tick_seq[snap.symbol] = new_ticks[-1].seq
        elif ticks and last_seen < 0:
            self._last_tick_seq[snap.symbol] = ticks[0].seq

        frame = {
            "frame_idx": len(self._active_frames),
            "ts": round(time.time(), 4),
            "sim_time_str": snap.sim_time_str,
            "symbol": snap.symbol,
            "last_price": snap.last_price,
            "prev_close": snap.prev_close,
            "open_price": snap.open_price,
            "high_price": snap.high_price,
            "low_price": snap.low_price,
            "limit_up": snap.limit_up,
            "limit_down": snap.limit_down,
            "total_volume_shares": snap.total_volume_shares,
            "total_turnover": snap.total_turnover,
            "market_regime": snap.market_regime,
            "asks": [[lvl.price, lvl.volume] for lvl in snap.asks[:10]],
            "bids": [[lvl.price, lvl.volume] for lvl in snap.bids[:10]],
            "new_ticks": [
                {
                    "time_str": t.time_str,
                    "price": t.price,
                    "quantity": t.quantity,
                    "side": t.side,
                    "is_big": t.is_big,
                    "event_tag": t.event_tag,
                }
                for t in new_ticks[-20:]
            ],
        }
        self._active_frames.append(frame)
        if len(self._active_frames) >= self.active_max_frames:
            self.stop()
        return True

    def stop(self) -> Optional[RecordingSessionSummary]:
        if not self.active or not self.active_session_id:
            return None
        sid = self.active_session_id
        ended_at = time.time()
        frames = list(self._active_frames)
        recorded_syms = sorted({f["symbol"] for f in frames} | self.active_symbols)
        jsonl_bytes = "\n".join(json.dumps(f, ensure_ascii=False, separators=(",", ":")) for f in frames).encode("utf-8")

        summary = RecordingSessionSummary(
            session_id=sid,
            symbols=recorded_syms,
            frame_count=len(frames),
            started_at=self.active_started_at,
            ended_at=ended_at,
            duration_sec=round(max(0.0, ended_at - self.active_started_at), 2),
            file_size_bytes=len(jsonl_bytes),
            note=self.active_note,
            source_mode=self.active_source_mode,
        )
        self._mem_sessions[sid] = (summary, frames)

        if self.recordings_dir is not None:
            try:
                self.recordings_dir.mkdir(parents=True, exist_ok=True)
                data_path = self.recordings_dir / f"{sid}.jsonl"
                meta_path = self.recordings_dir / f"{sid}.meta.json"
                tmp_d = data_path.with_suffix(".jsonl.tmp")
                tmp_m = meta_path.with_suffix(".meta.tmp")
                tmp_d.write_bytes(jsonl_bytes)
                tmp_m.write_text(json.dumps(summary.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp_d, data_path)
                os.replace(tmp_m, meta_path)
            except Exception:
                pass

        self.active = False
        self.active_session_id = None
        self.active_symbols = set()
        self.active_note = ""
        self._active_frames = []
        self._last_tick_seq = {}
        return summary

    def list_sessions(self) -> list[RecordingSessionSummary]:
        by_id: dict[str, RecordingSessionSummary] = {
            sid: meta for sid, (meta, _) in self._mem_sessions.items()
        }
        if self.recordings_dir is not None and self.recordings_dir.exists():
            for mf in self.recordings_dir.glob("*.meta.json"):
                try:
                    raw = json.loads(mf.read_text(encoding="utf-8"))
                    s = RecordingSessionSummary(**raw)
                    by_id.setdefault(s.session_id, s)
                except Exception:
                    continue
        return sorted(by_id.values(), key=lambda x: x.started_at, reverse=True)

    def load_session(self, session_id: str) -> tuple[RecordingSessionSummary, list[dict[str, Any]]]:
        if session_id in self._mem_sessions:
            return self._mem_sessions[session_id]
        if self.recordings_dir is not None:
            meta_path = self.recordings_dir / f"{session_id}.meta.json"
            data_path = self.recordings_dir / f"{session_id}.jsonl"
            if meta_path.exists() and data_path.exists():
                meta = RecordingSessionSummary(**json.loads(meta_path.read_text(encoding="utf-8")))
                lines = [ln for ln in data_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                frames = [json.loads(ln) for ln in lines]
                self._mem_sessions[session_id] = (meta, frames)
                return meta, frames
        raise KeyError(f"未找到回放录制会话: {session_id}")

    def delete_session(self, session_id: str) -> bool:
        existed = self._mem_sessions.pop(session_id, None) is not None
        self._replay_cursors.pop(session_id, None)
        if self.recordings_dir is not None:
            for suffix in (".meta.json", ".jsonl"):
                p = self.recordings_dir / f"{session_id}{suffix}"
                if p.exists():
                    try:
                        p.unlink()
                        existed = True
                    except Exception:
                        pass
        return existed

    def pop_replay_frames(
        self,
        session_id: str,
        steps: int = 1,
        reset: bool = False,
        frame_index: Optional[int] = None,
    ) -> tuple[RecordingSessionSummary, list[dict[str, Any]], int, int]:
        meta, frames = self.load_session(session_id)
        total = len(frames)
        if frame_index is not None:
            if total == 0:
                return meta, [], 0, 0
            idx = max(0, min(total - 1, int(frame_index)))
            nxt = min(total, idx + 1)
            self._replay_cursors[session_id] = nxt
            return meta, [frames[idx]], nxt, total
        if reset:
            self._replay_cursors[session_id] = 0
        cur = self._replay_cursors.get(session_id, 0)
        if cur >= total:
            return meta, [], cur, total
        nxt = min(total, cur + max(1, int(steps)))
        batch = frames[cur:nxt]
        self._replay_cursors[session_id] = nxt
        return meta, batch, nxt, total
