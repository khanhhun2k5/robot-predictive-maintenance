"""Giả lập bộ ghi của robot: ghi dần các mẫu lịch sử vào data/live/<robot>/data_motor_<k>.csv.

Dùng để chạy thử nguồn "Thư mục trực tiếp" của dashboard đúng như khi nối robot thật:
dashboard không biết dữ liệu đến từ robot hay từ trình giả lập.

    python -m src.live.simulator --speed 5            # phát cả ca, lặp vô hạn
    python -m src.live.simulator --session 20240325_155003 --speed 2 --once
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd

from src.ingestion.warehouse import DEFAULT_DB_PATH
from src.live.settings import N_MOTORS
from src.live.sources import LIVE_DIR, SESSION_GAP_S

HEADER = "time,position,temperature,voltage\n"


def playlist(db_path: Path = DEFAULT_DB_PATH, session_id: str | None = None) -> pd.DataFrame:
    """Mẫu lịch sử theo thứ tự thời gian, cột `t` = giây tính từ đầu ca."""
    with duckdb.connect(str(db_path), read_only=True) as con:
        df = con.execute("""
            SELECT session_id, motor_id, elapsed_s, position, temperature, voltage
            FROM samples
            WHERE ? IS NULL OR session_id = ?
            ORDER BY session_id, motor_id, time_s, sample_index
        """, [session_id, session_id]).df()
    if df.empty:
        raise SystemExit(f"Không có mẫu cho phiên {session_id!r}")
    lengths = df.groupby("session_id", sort=True).elapsed_s.max() + SESSION_GAP_S
    offsets = lengths.cumsum() - lengths
    df["t"] = df.elapsed_s + df.session_id.map(offsets)
    return df.sort_values(["t", "motor_id"], kind="stable").reset_index(drop=True)


def run(folder: Path, rows: pd.DataFrame, speed: float, once: bool, tick_s: float = 0.2) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    files = {k: folder / f"data_motor_{k}.csv" for k in range(1, N_MOTORS + 1)}
    base = 0.0
    while True:
        for p in files.values():
            p.write_text(HEADER, encoding="utf-8")
        start, cursor = time.time(), 0
        length = float(rows.t.max())
        while cursor < len(rows):
            now = (time.time() - start) * speed
            stop = rows.t.searchsorted(now, side="right")
            chunk = rows.iloc[cursor:stop]
            for k, g in chunk.groupby("motor_id"):
                with files[int(k)].open("a", encoding="utf-8") as f:
                    for r in g.itertuples(index=False):
                        f.write(f"{base + r.t:.3f},{r.position},{r.temperature},{r.voltage}\n")
            cursor = stop
            print(f"\r{now:8.1f}/{length:.0f} s · {cursor}/{len(rows)} mẫu", end="", flush=True)
            time.sleep(tick_s)
        print()
        if once:
            return
        base += length + SESSION_GAP_S


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--robot", default="robot01", help="tên thư mục trong data/live")
    ap.add_argument("--session", help="chỉ phát một phiên")
    ap.add_argument("--speed", type=float, default=5.0)
    ap.add_argument("--once", action="store_true", help="phát một lần rồi dừng")
    args = ap.parse_args()
    # Console Windows (cp1252/cp437) không in được tiếng Việt → không để lỗi in làm dừng bộ ghi.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    run(LIVE_DIR / args.robot, playlist(session_id=args.session), args.speed, args.once)


if __name__ == "__main__":
    main()
