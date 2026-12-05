"""Dựng hình (PNG + PDF) và bảng chính của báo cáo cảnh báo từ các CSV đã lưu.

Chạy sau `src.alerts.replay`, `src.alerts.followup` và `src.alerts.evaluation`:

    python -m src.alerts.report
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from src.alerts.consistency import key_results
from src.alerts.followup import BASE_THRESHOLD, DEADLINE_S
from src.alerts.plots import (
    plot_detection_delays, plot_threshold_tradeoffs, plot_unlabeled_alerts, plot_window_comparison,
)
from src.ingestion.warehouse import DEFAULT_DB_PATH
from src.reporting import FIGURES_DIR, TABLES_DIR, publication_style, save_figure, save_table
from src.paths import PROJECT_ROOT

REPORTS = PROJECT_ROOT / "reports"
FIGURE_DIR = FIGURES_DIR / "alerts"


@dataclass
class AlertReport:
    """Hình đã dựng, bảng đã xuất và đường dẫn các tệp đã lưu."""
    figures: dict = field(default_factory=dict)
    tables: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)


def load(folder: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(folder / f"{name}.csv", dtype={"session_id": "string"})


def session_durations(db_path: Path, split: str = "test") -> pd.Series | None:
    """Thời lượng (s) mỗi phiên theo DuckDB; None nếu chưa có kho."""
    if not Path(db_path).is_file():
        return None
    with duckdb.connect(str(db_path), read_only=True) as con:
        d = con.execute("SELECT session_id, max(elapsed_s) AS duration_s FROM samples "
                        "WHERE split = ? GROUP BY session_id", [split]).df()
    return d.set_index("session_id").duration_s


def build(reports: Path = REPORTS, figure_dir: Path = FIGURE_DIR, table_dir: Path = TABLES_DIR,
          db_path: Path | None = DEFAULT_DB_PATH) -> AlertReport:
    replay, followup = reports / "alert_replay", reports / "alert_followup"
    tradeoffs = load(replay, "threshold_tradeoffs")
    comparison = load(followup, "window_comparison")
    episodes = load(followup, "comparison_episodes")
    # Giữ nguyên chuỗi mốc bật (vd. "175.144750") thay vì đọc thành số rồi làm tròn.
    unlabeled = pd.read_csv(followup / "unlabeled_replay.csv",
                            dtype={"session_id": "string", "alert_times_s": "string"})
    selected = load(replay, "selected_thresholds")

    with publication_style():
        figures = {
            "alert_threshold_tradeoffs": plot_threshold_tradeoffs(tradeoffs, chosen=BASE_THRESHOLD),
            "alert_window_comparison": plot_window_comparison(comparison),
            "alert_detection_delays": plot_detection_delays(episodes, deadline_s=DEADLINE_S),
            "alert_unlabeled_timeline": plot_unlabeled_alerts(
                unlabeled, session_durations(db_path) if db_path is not None else None),
        }
        report = AlertReport(figures=figures)
        report.files = {name: save_figure(fig, name, directory=figure_dir) for name, fig in figures.items()}

    threshold_counts = (selected.groupby(["scenario", "threshold"]).size()
                        .rename("Số lượt giữ lại").reset_index()
                        .rename(columns={"scenario": "Hiệu chỉnh", "threshold": "Ngưỡng"}))
    tables = {
        "alert_key_results": (key_results(comparison),
                              "Kết quả phát lại khi giữ nguyên từng phiên để đánh giá"),
        "alert_threshold_tradeoffs": (
            tradeoffs[["scope", "threshold", "tp", "onsets", "recall", "false_alerts",
                       "false_per_motor_hour", "event_f1"]],
            "Quét ngưỡng trên dữ liệu hiệu chỉnh"),
        "alert_selected_thresholds": (threshold_counts, "Ngưỡng được chọn ở các lượt giữ lại một phiên"),
        "alert_onset_diagnostics": (load(followup, "onset_diagnostics"),
                                    "Mức tăng lớn nhất trong 15 s đầu của mọi mốc khởi phát quan sát được ở phiên lớn"),
        "alert_unlabeled_alerts": (unlabeled[unlabeled.alerts.gt(0)].reset_index(drop=True),
                                   "Các lần bật trên phiên test chưa có nhãn"),
    }
    for name, (frame, caption) in tables.items():
        report.tables[name] = frame
        report.files[f"table:{name}"] = save_table(frame, name, directory=table_dir, caption=caption)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=REPORTS)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()
    for name, paths in build(args.reports, db_path=args.db).files.items():
        print(name, *[p.relative_to(PROJECT_ROOT) if p.is_relative_to(PROJECT_ROOT) else p for p in paths])


if __name__ == "__main__":
    main()
