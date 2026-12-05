"""Hình Plotly của dashboard. Hàm thuần: nhận DataFrame, trả `go.Figure`."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.dashboard import data as d
from src.reporting import MOTOR_COLORS, PALETTE

STATUS_COLORS = {
    d.STATUS_NORMAL: PALETTE["neutral"],
    d.STATUS_FALSE: PALETTE["gold"],
    d.STATUS_DETECTED: PALETTE["green_dark"],
    d.STATUS_MISSED: PALETTE["red"],
    d.STATUS_CENSORED: PALETTE["grey"],
    d.STATUS_UNLABELED_QUIET: "#E8E8E8",
    d.STATUS_UNLABELED_ALERT: PALETTE["violet"],
}
FAULT_FILL = "rgba(182, 67, 66, 0.18)"    # đỏ nhạt: nhãn lỗi
ALERT_FILL = "rgba(224, 160, 48, 0.30)"   # cam: đang cảnh báo
FONT = dict(family="Arial, Helvetica, sans-serif", size=13, color=PALETTE["dark"])


def _layout(fig: go.Figure, title: str, height: int = 380) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0, xanchor="left", font=dict(size=15)),
        height=height, font=FONT, template="plotly_white",
        margin=dict(l=60, r=20, t=90, b=50),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


def _shade(fig: go.Figure, intervals: pd.DataFrame, color: str, row: int | None = None) -> None:
    for start, stop in intervals[["start_s", "stop_s"]].itertuples(index=False):
        kwargs = dict(row=row, col=1) if row else {}
        fig.add_vrect(x0=start, x1=max(stop, start + 0.1), fillcolor=color,
                      line_width=0, layer="below", **kwargs)


# --------------------------------------------------------------------------- #
# Tổng quan
# --------------------------------------------------------------------------- #
def status_heatmap(matrix: pd.DataFrame, lookback_s: int = d.PAIR_LOOKBACK_S) -> go.Figure:
    """Lưới phiên × động cơ, màu theo trạng thái cảnh báo."""
    present = [s for s in d.STATUS_ORDER if s in set(matrix.status)]
    codes = {s: i for i, s in enumerate(present)}
    table = matrix.assign(code=matrix.status.map(codes),
                          row=matrix.split + " · " + matrix.session_id.astype(str))
    z = table.pivot(index="row", columns="motor_id", values="code").sort_index(ascending=False)
    table["hover"] = table.status + "<br>" + table.detail.fillna("")
    text = table.pivot(index="row", columns="motor_id", values="hover").reindex(z.index)
    n = max(len(present), 1)
    scale = []
    for i, status in enumerate(present):
        scale += [[i / n, STATUS_COLORS[status]], [(i + 1) / n, STATUS_COLORS[status]]]
    fig = go.Figure(go.Heatmap(
        z=z.to_numpy(float), x=[f"Động cơ {m}" for m in z.columns], y=z.index,
        text=text.to_numpy(), hovertemplate="%{y}<br>%{x}: %{text}<extra></extra>",
        colorscale=scale or [[0, "#fff"], [1, "#fff"]], zmin=-0.5, zmax=n - 0.5,
        showscale=False, xgap=2, ygap=2,
    ))
    # Chú thích rời: mỗi trạng thái một ô màu.
    for status in present:
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=status,
                                 marker=dict(size=12, symbol="square", color=STATUS_COLORS[status])))
    fig.update_xaxes(side="top", showgrid=False)
    fig.update_yaxes(showgrid=False, tickfont=dict(size=11))
    _layout(fig, f"Trạng thái cảnh báo theo phiên × động cơ (cửa sổ {lookback_s} s)",
            height=max(460, 22 * len(z) + 170))
    fig.update_layout(margin=dict(t=90, b=70),
                      legend=dict(orientation="h", yanchor="top", y=-0.02, xanchor="left", x=0))
    return fig


def faults_by_motor(outcomes: pd.DataFrame, lookback_s: int) -> go.Figure:
    """Số đoạn lỗi train theo động cơ, tách theo kết luận (cùng định nghĩa với KPI)."""
    counts = (pd.crosstab(outcomes.motor_id, outcomes.outcome)
              .reindex(index=range(1, 7), columns=list(d.OUTCOME_ORDER), fill_value=0))
    colors = {d.OUTCOME_DETECTED: PALETTE["green_dark"], d.OUTCOME_MISSED: PALETTE["red"],
              d.OUTCOME_CENSORED: PALETTE["grey"]}
    fig = go.Figure()
    for outcome in d.OUTCOME_ORDER:
        fig.add_bar(x=[str(m) for m in counts.index], y=counts[outcome], name=outcome,
                    marker_color=colors[outcome])
    fig.update_layout(barmode="stack", legend_traceorder="normal")
    fig.update_xaxes(title="Động cơ", type="category")
    fig.update_yaxes(title="Số đoạn lỗi (train)", dtick=1)
    return _layout(fig, f"Đoạn lỗi theo động cơ (cửa sổ {lookback_s} s)")


# --------------------------------------------------------------------------- #
# Giám sát phiên
# --------------------------------------------------------------------------- #
def motor_timeseries(time: np.ndarray, temperature: np.ndarray, rise: np.ndarray,
                     active: np.ndarray, label: np.ndarray | None, threshold: float,
                     motor_id: int) -> go.Figure:
    """Nhiệt độ (trên) và mức tăng nhiệt so với ngưỡng (dưới) của một động cơ."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                        row_heights=[0.55, 0.45])
    color = MOTOR_COLORS.get(int(motor_id), PALETTE["blue"])
    fig.add_trace(go.Scattergl(x=time, y=temperature, mode="lines", name="Nhiệt độ",
                               line=dict(color=color, width=1.6)), row=1, col=1)
    fig.add_trace(go.Scattergl(x=time, y=rise, mode="lines", name="Mức tăng nhiệt",
                               line=dict(color=PALETTE["dark"], width=1.3)), row=2, col=1)
    fig.add_hline(y=threshold, line=dict(color=PALETTE["gold"], dash="dash", width=2),
                  annotation_text=f"Ngưỡng {threshold:g}", annotation_position="top left",
                  row=2, col=1)
    if label is not None and not pd.isna(label).all():
        faults = d.runs(time, np.asarray(label).astype(int) == 1)
        for row in (1, 2):
            _shade(fig, faults, FAULT_FILL, row)
    alerts = d.runs(time, active)
    for row in (1, 2):
        _shade(fig, alerts, ALERT_FILL, row)
    # Chú thích cho vùng tô (vrect không có legend riêng).
    for name, fill in (("Nhãn lỗi", FAULT_FILL), ("Đang cảnh báo", ALERT_FILL)):
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=name,
                                 marker=dict(size=12, symbol="square", color=fill)))
    fig.update_yaxes(title="Nhiệt độ (thang gốc)", row=1, col=1)
    fig.update_yaxes(title="Tăng nhiệt", row=2, col=1)
    fig.update_xaxes(title="Thời gian trong phiên (s)", row=2, col=1)
    return _layout(fig, f"Động cơ {motor_id}", height=460)


def session_overview(samples: pd.DataFrame, column: str, title: str, unit: str) -> go.Figure:
    """Một biến của cả 6 động cơ trên cùng trục thời gian."""
    fig = go.Figure()
    for motor, g in samples.groupby("motor_id"):
        fig.add_trace(go.Scattergl(x=g.elapsed_s, y=g[column], mode="lines", name=f"Động cơ {motor}",
                                   line=dict(color=MOTOR_COLORS.get(int(motor)), width=1.2)))
    fig.update_xaxes(title="Thời gian trong phiên (s)")
    fig.update_yaxes(title=unit)
    return _layout(fig, title, height=320)


# --------------------------------------------------------------------------- #
# Đánh giá cảnh báo
# --------------------------------------------------------------------------- #
def threshold_tradeoff(tradeoffs: pd.DataFrame, scope: str, threshold: float | None = None) -> go.Figure:
    """Recall khởi phát và cảnh báo giả/giờ theo ngưỡng (đánh giá trong mẫu)."""
    t = tradeoffs[tradeoffs.scope == scope].sort_values("threshold")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=t.threshold, y=t.recall * 100, name="Recall khởi phát (%)",
                             mode="lines+markers", line=dict(color=PALETTE["blue"], width=2.5)),
                  secondary_y=False)
    fig.add_trace(go.Scatter(x=t.threshold, y=t.false_per_motor_hour, name="Cảnh báo giả / giờ-động cơ",
                             mode="lines+markers", line=dict(color=PALETTE["red"], width=2.5)),
                  secondary_y=True)
    if threshold is not None:
        fig.add_vline(x=threshold, line=dict(color=PALETTE["gold"], dash="dash"),
                      annotation_text=f"Ngưỡng {threshold:g}")
    fig.update_xaxes(title="Ngưỡng tăng nhiệt")
    fig.update_yaxes(title="Recall (%)", range=[0, 100], secondary_y=False)
    fig.update_yaxes(title="Cảnh báo giả / giờ", type="log", secondary_y=True, showgrid=False)
    return _layout(fig, "Đánh đổi theo ngưỡng (toàn bộ phiên train)")


def window_comparison(window: pd.DataFrame, evaluation: str = "all") -> go.Figure:
    """So sánh cửa sổ 5 s và 10 s cho hai cách hiệu chỉnh."""
    w = window[window.evaluation == evaluation].copy()
    w["config"] = w.scenario.map({"include_heavy": "Có phiên lớn", "exclude_heavy": "Loại phiên lớn"})
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Phát hiện trong 15 s", "Cảnh báo giả"))
    for (lookback, g), color in zip(w.groupby("lookback_s"), (PALETTE["blue"], PALETTE["teal"])):
        name = f"Cửa sổ {lookback} s"
        fig.add_bar(x=g.config, y=g.detected_within_15s, name=name, marker_color=color,
                    text=[f"{a}/{b}" for a, b in zip(g.detected_within_15s, g.observed_onsets)],
                    row=1, col=1)
        fig.add_bar(x=g.config, y=g.false_alerts, name=name, marker_color=color,
                    showlegend=False, text=g.false_alerts, row=1, col=2)
    fig.update_yaxes(title="Số khởi phát", row=1, col=1)
    fig.update_yaxes(title="Số lần", row=1, col=2)
    fig.update_layout(barmode="group")
    return _layout(fig, "So sánh cửa sổ lookback (leave-one-session-out)")


def delay_histogram(episodes: pd.DataFrame, scenario: str, deadline_s: float = d.DEADLINE_S) -> go.Figure:
    delays = episodes[(episodes.scenario == scenario)].delay_s.dropna()
    fig = go.Figure(go.Histogram(x=delays, nbinsx=20, marker_color=PALETTE["blue2"], name="Đoạn lỗi"))
    fig.add_vline(x=deadline_s, line=dict(color=PALETTE["red"], dash="dash"),
                  annotation_text=f"Hạn {deadline_s:g} s")
    fig.update_xaxes(title="Độ trễ từ khởi phát tới cảnh báo (s)")
    fig.update_yaxes(title="Số đoạn lỗi", dtick=1)
    return _layout(fig, f"Độ trễ phát hiện, cửa sổ {d.PAIR_LOOKBACK_S} s ({len(delays)} đoạn được cảnh báo)")


def selected_thresholds(selected: pd.DataFrame) -> go.Figure:
    """Ngưỡng được chọn ở mỗi lượt leave-one-session-out."""
    fig = go.Figure()
    for scenario, color, label in (("include_heavy", PALETTE["blue"], "Có phiên lớn"),
                                   ("exclude_heavy", PALETTE["teal"], "Loại phiên lớn")):
        s = selected[selected.scenario == scenario]
        fig.add_trace(go.Scatter(x=s.session_id, y=s.threshold, mode="markers", name=label,
                                 marker=dict(color=color, size=9)))
    fig.update_xaxes(title="Phiên để riêng", tickangle=-45)
    fig.update_yaxes(title="Ngưỡng được chọn")
    return _layout(fig, "Ngưỡng hiệu chỉnh ở mỗi lượt")


# --------------------------------------------------------------------------- #
# Chất lượng dữ liệu
# --------------------------------------------------------------------------- #
def quality_pareto(rules: pd.DataFrame) -> go.Figure:
    r = rules.sort_values("n_violations")
    fig = go.Figure(go.Bar(x=r.n_violations, y=r.rule, orientation="h", marker_color=PALETTE["blue2"],
                           text=[f"{p:.3f}%" for p in r.pct_of_rows], textposition="outside",
                           customdata=r.dimension,
                           hovertemplate="%{y}<br>%{x} mẫu · chiều: %{customdata}<extra></extra>"))
    fig.update_xaxes(title="Số mẫu vi phạm")
    return _layout(fig, "Vi phạm theo quy tắc chất lượng")


def quality_heatmap(heat: pd.DataFrame, split: str) -> go.Figure:
    h = heat[heat.split == split].pivot(index="session_id", columns="motor_id", values="pct_issue")
    h = h.sort_index(ascending=False)
    fig = go.Figure(go.Heatmap(
        z=h.to_numpy(float), x=[f"Động cơ {m}" for m in h.columns], y=h.index.astype(str),
        colorscale=[[0, "#FFFFFF"], [1, PALETTE["red"]]], colorbar=dict(title="% mẫu"),
        hovertemplate="%{y} · %{x}<br>%{z:.2f}% mẫu có vấn đề<extra></extra>", xgap=2, ygap=2,
    ))
    fig.update_xaxes(side="top")
    return _layout(fig, f"Tỉ lệ mẫu có vấn đề – tập {split}", height=max(360, 22 * len(h) + 120))
