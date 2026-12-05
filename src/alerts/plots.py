"""Biểu đồ cho báo cáo phát lại cảnh báo tăng nhiệt.

Mỗi hàm nhận DataFrame đã lưu trong `reports/` và trả về `matplotlib.figure.Figure`
dựng bằng API hướng đối tượng, nên không đổi backend của notebook đang chạy.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import ScalarFormatter

from src.reporting import MOTOR_COLORS, PALETTE

WINDOW_COLORS = {5: PALETTE["blue"], 10: PALETTE["gold"]}
SCOPE_STYLE = {
    "all": dict(color=PALETTE["blue"], marker="o", label="Tất cả phiên"),
    "without_heavy": dict(color=PALETTE["teal"], marker="s", linestyle="--", label="Bỏ phiên lớn"),
}
SCENARIO_NAMES = {"include_heavy": "Có phiên lớn", "exclude_heavy": "Loại phiên lớn"}


def _require(frame: pd.DataFrame, columns: list[str], name: str) -> None:
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise ValueError(f"Bảng {name} thiếu cột: {', '.join(missing)}")


def _window_color(window) -> str:
    return WINDOW_COLORS.get(int(window), PALETTE["grey"])


def plot_onset_diagnostics(traces: list[dict], threshold: float, session_id: str = "") -> Figure:
    """Nhiệt độ và mức tăng quanh từng mốc khởi phát; mỗi đợt một hàng, hai cột."""
    if not traces:
        fig = Figure(figsize=(7, 1.6))
        ax = fig.add_subplot()
        ax.set_axis_off()
        ax.text(0.5, 0.5, "Không có mốc khởi phát quan sát được", ha="center", va="center")
        return fig
    windows = sorted(traces[0]["rises"])
    fig = Figure(figsize=(10, 1.85 * len(traces) + 0.9), layout="constrained")
    axes = fig.subplots(len(traces), 2, sharex=True, squeeze=False)
    for row, trace in zip(axes, traces):
        relative, within = trace["relative_s"], trace["within"]
        temp_ax, rise_ax = row
        for ax in row:
            if within.any():
                ax.axvspan(0, relative[within][-1], color=PALETTE["gold_light"], alpha=0.8, lw=0, zorder=0)
            ax.axvline(0, color=PALETTE["dark"], lw=0.9, ls=":")
        temp_ax.plot(relative, trace["temperature"], color=PALETTE["dark"], lw=1.2)
        temp_ax.set_ylabel(f"M{trace['motor_id']}\n{trace['onset_s']:.1f} s".replace(".", ","))
        for window in windows:
            rise_ax.plot(relative, trace["rises"][window], color=_window_color(window), lw=1.4)
        rise_ax.axhline(threshold, color=PALETTE["red"], ls="--", lw=1.1)
    axes[0, 0].set_title("Nhiệt độ gốc")
    axes[0, 1].set_title("Mức tăng nhiệt")
    handles = [Line2D([], [], color=_window_color(w), lw=1.6, label=f"Cửa sổ {w} s") for w in windows]
    handles += [Line2D([], [], color=PALETTE["red"], ls="--", label=f"Ngưỡng {threshold:g}"),
                Patch(color=PALETTE["gold_light"], label="Nhãn 1")]
    fig.legend(handles=handles, loc="outside upper center", ncol=len(handles))
    for ax in axes[-1]:
        ax.set_xlabel("Giây so với lúc nhãn chuyển 0 → 1")
    if session_id:
        fig.supylabel(f"Phiên {session_id} · động cơ, mốc khởi phát", fontsize=9.5)
    return fig


def plot_threshold_tradeoffs(tradeoffs: pd.DataFrame, chosen: float | None = None) -> Figure:
    """Ba bảng: tỷ lệ phát hiện đợt, cảnh báo giả/giờ-động cơ và F1 theo đợt theo ngưỡng."""
    _require(tradeoffs, ["scope", "threshold", "recall", "false_per_motor_hour", "event_f1"], "threshold_tradeoffs")
    fig = Figure(figsize=(11, 3.4), layout="constrained")
    axes = fig.subplots(1, 3, sharex=True)
    panels = [("recall", "Tỷ lệ đợt được phát hiện", "a"),
              ("false_per_motor_hour", "Cảnh báo giả / giờ-động cơ", "b"),
              ("event_f1", "F1 theo đợt", "c")]
    for ax, (column, label, tag) in zip(axes, panels):
        for scope, style in SCOPE_STYLE.items():
            d = tradeoffs[tradeoffs.scope.eq(scope)].sort_values("threshold")
            if not d.empty:
                ax.plot(d.threshold, d[column], ms=4.5, **style)
        if chosen is not None:
            ax.axvline(chosen, color=PALETTE["red"], ls=":", lw=1.2)
        ax.set_title(f"({tag}) {label}", fontsize=10.5)
        ax.set_xlabel("Ngưỡng mức tăng (thang gốc)")
    axes[1].set_yscale("symlog", linthresh=1, linscale=0.6)
    axes[1].set_ylim(0, None)
    axes[1].yaxis.set_major_formatter(ScalarFormatter())
    axes[0].set_ylim(0, 1.02)
    axes[2].set_ylim(0, None)
    handles = [Line2D([], [], **{k: v for k, v in s.items()}) for s in SCOPE_STYLE.values()]
    if chosen is not None:
        handles.append(Line2D([], [], color=PALETTE["red"], ls=":", label=f"Ngưỡng chọn = {chosen:g}"))
    fig.legend(handles=handles, loc="outside upper center", ncol=len(handles))
    return fig


def plot_window_comparison(comparison: pd.DataFrame, evaluation: str = "all") -> Figure:
    """So sánh cửa sổ 5/10 s × hai cách hiệu chỉnh: phát hiện trong 15 s và cảnh báo giả."""
    _require(comparison, ["lookback_s", "scenario", "evaluation", "observed_onsets",
                          "detected_within_15s", "false_alerts", "false_per_motor_hour"], "window_comparison")
    d = comparison[comparison.evaluation.eq(evaluation)]
    if d.empty:
        raise ValueError(f"Không có dòng evaluation = {evaluation!r}")
    scenarios = [s for s in SCENARIO_NAMES if s in set(d.scenario)]
    windows = sorted(d.lookback_s.unique())
    x = np.arange(len(scenarios))
    width = 0.8 / len(windows)
    fig = Figure(figsize=(9, 3.4), layout="constrained")
    axes = fig.subplots(1, 2)
    for k, window in enumerate(windows):
        rows = d[d.lookback_s.eq(window)].set_index("scenario").reindex(scenarios)
        offset = (k - (len(windows) - 1) / 2) * width
        recall = rows.detected_within_15s / rows.observed_onsets.where(rows.observed_onsets > 0)
        for ax, values, labels in [
            (axes[0], recall, ["" if pd.isna(a) or pd.isna(b) else f"{a:.0f}/{b:.0f}"
                               for a, b in zip(rows.detected_within_15s, rows.observed_onsets)]),
            (axes[1], rows.false_per_motor_hour,
             ["" if pd.isna(v) else f"{v:.2f}".replace(".", ",") for v in rows.false_per_motor_hour]),
        ]:
            bars = ax.bar(x + offset, values, width, color=_window_color(window), edgecolor="black",
                          linewidth=0.8, label=f"Cửa sổ {window} s")
            ax.bar_label(bars, labels=labels, padding=2, fontsize=8.5)
    for ax, title in zip(axes, ["(a) Phát hiện trong 15 s sau khởi phát",
                                "(b) Cảnh báo giả / giờ-động cơ"]):
        ax.set_xticks(x, [SCENARIO_NAMES[s] for s in scenarios])
        ax.set_title(title, fontsize=10.5)
        ax.grid(axis="x", visible=False)
        ax.margins(y=0.18)
    axes[0].set_ylim(0, 1.05)
    axes[0].set_ylabel("Tỷ lệ đợt có khởi phát")
    axes[0].legend(loc="upper right")
    return fig


def plot_detection_delays(episodes: pd.DataFrame, scenario: str = "include_heavy",
                          deadline_s: float = 15) -> Figure:
    """Độ trễ từ mốc 0 → 1 đến lần bật đầu tiên, theo cửa sổ; đợt bỏ sót ghi số đếm."""
    _require(episodes, ["scenario", "lookback_s", "onset_observed", "delay_s"], "comparison_episodes")
    d = episodes[episodes.scenario.eq(scenario) & episodes.onset_observed.astype(bool)]
    windows = sorted(d.lookback_s.unique())
    fig = Figure(figsize=(7, 1.1 + 0.75 * max(len(windows), 1)), layout="constrained")
    ax = fig.add_subplot()
    rng = np.random.default_rng(0)
    labels = []
    for y, window in enumerate(windows):
        delays = d.loc[d.lookback_s.eq(window), "delay_s"].dropna().to_numpy(dtype=float)
        # Cùng định nghĩa với detected_within_15s: bật trong [0, hạn]; bật muộn vẫn vẽ nhưng tính bỏ sót.
        detected = int(np.count_nonzero((delays >= 0) & (delays <= deadline_s)))
        missed = int(d.lookback_s.eq(window).sum()) - detected
        ax.scatter(delays, y + rng.uniform(-0.12, 0.12, len(delays)), s=42, color=_window_color(window),
                   edgecolor="black", linewidth=0.6, zorder=3)
        if len(delays):
            ax.plot([np.median(delays)] * 2, [y - 0.28, y + 0.28], color=PALETTE["dark"], lw=2)
        labels.append(f"Cửa sổ {window} s\n{detected} phát hiện · {missed} bỏ sót")
    ax.axvline(deadline_s, color=PALETTE["red"], ls="--", lw=1.1)
    ax.set_yticks(range(len(windows)), labels)
    ax.set_ylim(-0.6, len(windows) - 0.4)
    ax.set_xlim(left=0, right=max(deadline_s, ax.get_xlim()[1]) * 1.05)
    ax.set_xlabel("Độ trễ phát hiện (s); vạch đen = trung vị, nét đỏ = hạn 15 s")
    ax.grid(axis="y", visible=False)
    return fig


def plot_unlabeled_alerts(unlabeled: pd.DataFrame, durations: pd.Series | None = None) -> Figure:
    """Mốc bật cảnh báo trên các phiên chưa có nhãn; mỗi hàng một phiên, màu theo động cơ."""
    _require(unlabeled, ["session_id", "motor_id", "alert_times_s"], "unlabeled_replay")
    sessions = sorted(unlabeled.session_id.astype(str).unique())
    fig = Figure(figsize=(9, 0.8 + 0.36 * max(len(sessions), 1)), layout="constrained")
    ax = fig.add_subplot()
    if durations is not None:
        span = durations.reindex(sessions)
        ax.barh(range(len(sessions)), span, color=PALETTE["neutral"], alpha=0.45, height=0.55, zorder=0)
    motors_seen = set()
    for y, session in enumerate(sessions):
        for row in unlabeled[unlabeled.session_id.astype(str).eq(session)].itertuples():
            text = "" if pd.isna(row.alert_times_s) else str(row.alert_times_s)
            times = [float(t) for t in text.split("|") if t.strip()]
            if times:
                motors_seen.add(int(row.motor_id))
                ax.scatter(times, [y] * len(times), marker="v", s=70, zorder=3,
                           color=MOTOR_COLORS.get(int(row.motor_id), PALETTE["grey"]),
                           edgecolor="black", linewidth=0.6)
    ax.set_yticks(range(len(sessions)), sessions)
    ax.invert_yaxis()
    ax.set_xlim(left=0)
    ax.set_xlabel("Giây từ đầu phiên" + ("; nền xám = thời lượng phiên" if durations is not None else ""))
    ax.grid(axis="y", visible=False)
    if motors_seen:
        fig.legend(handles=[Line2D([], [], marker="v", ls="", ms=8, color=MOTOR_COLORS.get(m, PALETTE["grey"]),
                                  markeredgecolor="black", label=f"M{m}") for m in sorted(motors_seen)],
                  loc="outside right upper", title="Động cơ")
    else:
        ax.text(0.5, 0.5, "Không có lần bật nào", transform=ax.transAxes, ha="center", va="center")
    return fig
