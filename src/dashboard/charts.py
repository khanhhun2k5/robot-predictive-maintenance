"""Hình Plotly của dashboard v3. Hàm thuần: nhận DataFrame, trả `go.Figure`.

Quy tắc (docs/design/DESIGN.md, skill dataviz): một trục y; nhấn mạnh thay vì 6 màu cùng lúc;
màu động cơ cố định; màu trạng thái chỉ cho trạng thái; luôn có hover; số định dạng kiểu Việt.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly import shapeannotation

from src.dashboard import theme as th
from src.live import engine

C = th.color


def _fig(title: str | None = None, height: int = 320, **extra) -> go.Figure:
    return go.Figure(layout=th.plotly_layout(title, height, **extra))


# --------------------------------------------------------------------------- #
# Đường/vùng tham chiếu và chú thích — gom lại rồi gán một lần
# --------------------------------------------------------------------------- #
# `fig.add_hline/add_vrect/add_annotation` của Plotly kiểm tra lưới subplot và gán lại cả bộ shape ở mỗi
# lần gọi (~5–10 ms/lần, O(n²) theo số shape). Biểu đồ trực tiếp vẽ lại mỗi giây với hàng chục vùng tô
# mức cảnh báo, nên ta dựng dict giống hệt Plotly sinh ra (biểu đồ đơn, không subplot), gom theo hình,
# và `_flush` gán một lần trước khi trả về. Phần chờ gắn vào chính đối tượng hình (thuộc tính riêng).
_SPAN_ARGS = {
    "hline": lambda a: dict(type="line", x0=0, x1=1, y0=a.pop("y"), y1=None),
    "vline": lambda a: dict(type="line", x0=a.pop("x"), x1=None, y0=0, y1=1),
    "hrect": lambda a: dict(type="rect", x0=0, x1=1, y0=a.pop("y0"), y1=a.pop("y1")),
    "vrect": lambda a: dict(type="rect", x0=a.pop("x0"), x1=a.pop("x1"), y0=0, y1=1),
}


def _pending(fig: go.Figure) -> tuple[list[dict], list[dict]]:
    if getattr(fig, "_pm_pending", None) is None:
        fig._pm_pending = ([], [])
    return fig._pm_pending


def _span(fig: go.Figure, kind: str, **kwargs: Any) -> None:
    shape_args = _SPAN_ARGS[kind](kwargs)
    if shape_args["y1"] is None:
        shape_args["y1"] = shape_args["y0"]
    if shape_args["x1"] is None:
        shape_args["x1"] = shape_args["x0"]
    shape_kw, ann_kw = shapeannotation.split_dict_by_key_prefix(kwargs, "annotation_")
    refs = dict(xref="x domain", yref="y") if kind[0] == "h" else dict(xref="x", yref="y domain")
    shapes, annotations = _pending(fig)
    shapes.append({**shape_args, **shape_kw, **refs})
    ann = shapeannotation.axis_spanning_shape_annotation(None, kind, shape_args, ann_kw)
    if ann is not None:
        annotations.append({**ann, **refs})


def _hline(fig: go.Figure, y: float, **kw: Any) -> None:
    _span(fig, "hline", y=y, **kw)


def _vline(fig: go.Figure, x: float, **kw: Any) -> None:
    _span(fig, "vline", x=x, **kw)


def _hrect(fig: go.Figure, y0: float, y1: float, **kw: Any) -> None:
    _span(fig, "hrect", y0=y0, y1=y1, **kw)


def _vrect(fig: go.Figure, x0: float, x1: float, **kw: Any) -> None:
    _span(fig, "vrect", x0=x0, x1=x1, **kw)


def _annotate(fig: go.Figure, **kw: Any) -> None:
    _pending(fig)[1].append(kw)


def _flush(fig: go.Figure) -> go.Figure:
    shapes, annotations = getattr(fig, "_pm_pending", None) or ([], [])
    fig._pm_pending = None
    if shapes or annotations:
        fig.update_layout(shapes=(*fig.layout.shapes, *shapes), annotations=(*fig.layout.annotations, *annotations))
    return fig


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _vn(fmt: str | Callable[[Any], str], v: Any) -> str:
    """Định dạng số kiểu VN: hàm thì gọi thẳng; chuỗi format thì đổi dấu chấm/phẩy, dấu trừ thật."""
    if callable(fmt):
        return fmt(v)
    text = fmt.format(v)
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".").replace("-", "−")


def level_runs(t: np.ndarray, level: np.ndarray, min_level: int = engine.WATCH) -> pd.DataFrame:
    """Các đoạn liên tiếp cùng mức ≥ `min_level` (để tô nền biểu đồ)."""
    t, level = np.asarray(t, float), np.asarray(level, int)
    if not len(t):
        return pd.DataFrame(columns=["start", "stop", "level"])
    change = np.r_[True, level[1:] != level[:-1]]
    starts = np.flatnonzero(change)
    stops = np.r_[starts[1:], len(t)]
    runs = pd.DataFrame({"start": t[starts], "stop": t[stops - 1], "level": level[starts]})
    return runs[runs.level >= min_level].reset_index(drop=True)


def _shade_levels(fig: go.Figure, runs: pd.DataFrame, row: int | None = None) -> None:
    for r in runs.itertuples(index=False):
        if r.level == engine.OFFLINE:
            color = _rgba(C("status.offline"), 0.18)
        else:
            color = _rgba(C(f"status.{engine.LEVEL_CODES[r.level]}"), 0.22 if r.level >= engine.ALERT else 0.12)
        _vrect(fig, x0=r.start, x1=max(r.stop, r.start + 0.2), fillcolor=color, line_width=0, layer="below")


# --------------------------------------------------------------------------- #
# Trang 1 — Trung tâm cảnh báo
# --------------------------------------------------------------------------- #
def headroom_chart(window: pd.DataFrame, levels: dict[int, int], limits: dict[int, float],
                   now: float, span_s: float) -> go.Figure:
    """Khoảng cách tới giới hạn của 6 động cơ trên một trục chung (0 = chạm giới hạn).

    Động cơ ở mức ≥ Theo dõi: màu động cơ, dày 3 px, ghi tên ở đầu đường; còn lại xám mảnh.
    """
    fig = _fig(height=300, hovermode="x unified")
    _hrect(fig, y0=0, y1=12, fillcolor=_rgba(C("status.critical"), 0.10), line_width=0, layer="below")
    _hline(fig, y=0, line=dict(color=C("status.critical"), width=1.5, dash="dash"),
                  annotation_text="Giới hạn", annotation_position="top left",
                  annotation_font=dict(color=C("status.critical"), size=11))
    order = sorted(limits, key=lambda m: (levels.get(m, 0) != engine.NORMAL, m))   # nhấn vẽ sau cùng
    for m in order:
        g = window[(window.motor_id == m) & window.valid]
        if g.empty:
            continue
        g = g.groupby(np.floor(g.t * 2) / 2).temperature.median()     # 2 Hz cho nhẹ
        y = g.to_numpy() - limits[m]
        emphasized = levels.get(m, 0) != engine.NORMAL
        color = th.motor_color(m) if emphasized else C("chart.deemphasis")
        fig.add_trace(go.Scatter(
            x=g.index - now, y=y, mode="lines", name=f"Động cơ {m}",
            line=dict(color=color, width=3 if emphasized else 1.2),
            hovertemplate=f"Động cơ {m}: %{{y:+.0f}} °C so với giới hạn<extra></extra>",
        ))
        if emphasized:   # chỉ ghi tên đường được nhấn; đường xám xem bằng hover
            _annotate(fig, x=0, y=y[-1], text=f"ĐC{m}", showarrow=False, xanchor="left", xshift=4,
                               font=dict(color=color, size=12))
    fig.update_xaxes(title="Giây trước hiện tại", range=[-span_s, span_s * 0.06], ticksuffix=" s")
    fig.update_yaxes(title="°C so với giới hạn", ticksuffix="")
    fig.update_layout(showlegend=False)
    return _flush(fig)


# --------------------------------------------------------------------------- #
# Trang 2 — Chi tiết động cơ
# --------------------------------------------------------------------------- #
def motor_temperature_chart(trace: pd.DataFrame, band: pd.Series, limit: float, now: float,
                            forecast: pd.DataFrame | None, motor_id: int, span_s: float) -> go.Figure:
    """Nhiệt theo thời gian + dải thường gặp (neo) + vạch giới hạn + nền theo mức + nón dự báo."""
    fig = _fig(height=360, hovermode="x unified")
    t = trace.t.to_numpy() - now
    _shade_levels(fig, level_runs(t, trace.level.to_numpy()))
    _hrect(fig, y0=band.p05, y1=band.p95, fillcolor=C("chart.normal_band"), line_width=0, layer="below")
    _annotate(fig, x=-span_s, y=band.p95, text="Dải thường gặp P5–P95", showarrow=False, xanchor="left",
                       yanchor="bottom", font=dict(color=C("ink.secondary"), size=10))
    _hline(fig, y=limit, line=dict(color=C("status.critical"), width=1.5, dash="dash"),
                  annotation_text=f"Giới hạn {th.num(limit)} °C", annotation_position="top left",
                  annotation_font=dict(color=C("status.critical"), size=11))
    valid = trace.valid.to_numpy()
    fig.add_trace(go.Scatter(x=t[valid], y=trace.temperature.to_numpy()[valid], mode="lines",
                             name="Nhiệt đo", line=dict(color=th.motor_color(motor_id), width=2),
                             hovertemplate="%{y:.0f} °C<extra>Nhiệt đo</extra>"))
    if forecast is not None and len(forecast):
        x = forecast.sec.to_numpy() - now
        fig.add_trace(go.Scatter(x=np.r_[x, x[::-1]], y=np.r_[forecast.hi, forecast.lo[::-1]],
                                 fill="toself", fillcolor=C("chart.forecast_band"), line=dict(width=0),
                                 name="Dải dự báo 80 %", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=x, y=forecast.yhat, mode="lines", name="Dự báo",
                                 line=dict(color=C("chart.forecast"), width=2, dash="dot"),
                                 hovertemplate="%{y:.1f} °C<extra>Dự báo</extra>"))
    _vline(fig, x=0, line=dict(color=C("chart.axis"), width=1))
    horizon = 0 if forecast is None or not len(forecast) else float(forecast.sec.max() - now)
    fig.update_xaxes(title="Giây so với hiện tại", range=[-span_s, max(horizon, span_s * 0.05)], ticksuffix=" s")
    fig.update_yaxes(title="°C")
    return _flush(fig)


def rise_chart(trace: pd.DataFrame, now: float, threshold: float, watch_rise: float, span_s: float) -> go.Figure:
    fig = _fig(height=220, hovermode="x unified")
    _hline(fig, y=threshold, line=dict(color=C("status.alert"), width=1.2, dash="dash"),
                  annotation_text=f"Cảnh báo ≥ {th.num(threshold, 1)}", annotation_position="top left",
                  annotation_font=dict(color=C("status.alert"), size=10))
    _hline(fig, y=watch_rise, line=dict(color=C("status.watch"), width=1, dash="dot"),
                  annotation_text=f"Theo dõi ≥ {th.num(watch_rise, 1)}", annotation_position="bottom left",
                  annotation_font=dict(color=C("status.watch"), size=10))
    fig.add_trace(go.Scatter(x=trace.t - now, y=trace.rise, mode="lines", name="Mức tăng 5 s",
                             line=dict(color=C("ink.primary"), width=1.6),
                             hovertemplate="%{y:+.1f} °C/5 s<extra></extra>"))
    fig.update_xaxes(range=[-span_s, 0], ticksuffix=" s")
    fig.update_yaxes(title="°C / 5 s")
    fig.update_layout(showlegend=False)
    return _flush(fig)


def small_series_chart(trace: pd.DataFrame, column: str, now: float, title: str, unit: str,
                       span_s: float) -> go.Figure:
    fig = _fig(title, height=200, hovermode="x unified")
    fig.add_trace(go.Scatter(x=trace.t - now, y=trace[column], mode="lines",
                             line=dict(color=C("ink.secondary"), width=1.4),
                             hovertemplate=f"%{{y:,.0f}} {unit}<extra></extra>"))
    fig.update_xaxes(range=[-span_s, 0], ticksuffix=" s")
    fig.update_layout(showlegend=False, margin=dict(l=56, r=16, t=40, b=30))
    return _flush(fig)


def event_chart(trace: pd.DataFrame, start_s: float, end_s: float, limit: float, motor_id: int,
                pad_s: float = 60) -> go.Figure:
    """Drill-through một lần báo động: nhiệt, nền theo mức, nhãn sự cố (nếu có)."""
    w = trace[(trace.t >= start_s - pad_s) & (trace.t <= end_s + pad_s)]
    fig = _fig(height=300, hovermode="x unified")
    _shade_levels(fig, level_runs(w.t.to_numpy(), w.level.to_numpy()))
    if "label" in w and w.label.notna().any():
        fault = level_runs(w.t.to_numpy(), w.label.fillna(0).to_numpy().astype(int), 1)
        for r in fault.itertuples(index=False):
            fig.add_shape(type="rect", x0=r.start, x1=r.stop, y0=0, y1=0.04, yref="paper",
                          fillcolor=C("status.critical"), line_width=0)
        _annotate(fig, x=w.t.min(), y=0.05, yref="paper", text="▬ sự cố đã ghi nhận", showarrow=False,
                           xanchor="left", font=dict(color=C("status.critical"), size=10))
    _hline(fig, y=limit, line=dict(color=C("status.critical"), width=1.2, dash="dash"))
    v = w[w.valid]
    fig.add_trace(go.Scatter(x=v.t, y=v.temperature, mode="lines", line=dict(color=th.motor_color(motor_id), width=2),
                             name="Nhiệt", hovertemplate="%{y:.0f} °C · mức tăng %{customdata:+.1f}<extra></extra>",
                             customdata=v.rise))
    _vline(fig, x=start_s, line=dict(color=C("ink.secondary"), width=1, dash="dot"),
                  annotation_text="Bật báo động", annotation_font=dict(size=10, color=C("ink.secondary")))
    fig.update_xaxes(title="Giây trong phiên", ticksuffix=" s")
    fig.update_yaxes(title="°C")
    fig.update_layout(showlegend=False)
    return _flush(fig)


# --------------------------------------------------------------------------- #
# Trang 4 — Hiệu quả cảnh báo
# --------------------------------------------------------------------------- #
def tradeoff_chart(kpi: pd.DataFrame, selected: float) -> go.Figure:
    """Đường đánh đổi: % bắt kịp (trục y) theo báo giả/giờ (trục x), điểm = ngưỡng."""
    fig = _fig(height=340)
    fig.add_trace(go.Scatter(
        x=kpi.false_per_motor_hour, y=kpi.recall_deadline, mode="lines+markers+text",
        # Nhãn chỉ ở hai đầu đường và điểm đang chọn (tránh chữ đè nhau); điểm khác xem bằng di chuột.
        text=[f"ngưỡng {th.num(t, 1)}" if t in (kpi.threshold.min(), kpi.threshold.max(), selected) else ""
              for t in kpi.threshold], textposition="top center",
        textfont=dict(color=C("ink.secondary"), size=10),
        line=dict(color=C("chart.deemphasis"), width=2), marker=dict(size=8, color=C("chart.deemphasis")),
        customdata=np.c_[kpi.threshold, kpi.false_alerts, kpi.detected_within_deadline, kpi.observed_onsets],
        hovertemplate=("Ngưỡng %{customdata[0]}<br>Bắt kịp %{customdata[2]}/%{customdata[3]} (%{y:.0%})"
                       "<br>Báo giả %{customdata[1]} lần · %{x:.2f}/giờ<extra></extra>"),
    ))
    sel = kpi[kpi.threshold == selected]
    fig.add_trace(go.Scatter(x=sel.false_per_motor_hour, y=sel.recall_deadline, mode="markers",
                             marker=dict(size=16, color=C("chart.forecast"),
                                         line=dict(color=C("ink.primary"), width=2)),
                             hoverinfo="skip", name="Đang chọn"))
    fig.update_xaxes(title="Báo giả / giờ-động cơ (càng trái càng yên)", type="log",
                     tickvals=[0.1, 0.3, 1, 3, 10, 30], ticktext=["0,1", "0,3", "1", "3", "10", "30"])
    # log không nhận 0 → đặt điểm báo giả 0 sát mép trái
    fig.data[0].x = np.maximum(kpi.false_per_motor_hour.to_numpy(float), 0.08)
    fig.data[1].x = np.maximum(sel.false_per_motor_hour.to_numpy(float), 0.08)
    fig.update_yaxes(title="% sự cố cảnh báo kịp ≤ 15 s", tickformat=".0%", range=[0, 1.05])
    fig.update_layout(showlegend=False)
    return _flush(fig)


OUTCOME_COLORS = {"Kịp": "status.good", "Trễ": "status.watch", "Bỏ sót": "status.critical",
                  "Không rõ khởi phát": "chart.deemphasis"}


def dumbbell_chart(episodes: pd.DataFrame, deadline_s: float) -> go.Figure:
    """Mỗi sự cố một hàng: khởi phát (0) → lần cảnh báo đầu; khoảng cách = độ trễ."""
    e = episodes.copy()
    e["row"] = "ĐC" + e.motor_id.astype(str) + " · " + e.session_id.str[4:8] + "/" + e.session_id.str[2:4] \
        + " #" + e.episode_no.astype(str)
    e = e.sort_values(["outcome", "lag_first_alert_s"], na_position="last")
    fig = _fig(height=max(260, 26 * len(e) + 80))
    _vrect(fig, x0=0, x1=deadline_s, fillcolor=_rgba(C("status.good"), 0.08), line_width=0, layer="below")
    _vline(fig, x=deadline_s, line=dict(color=C("status.good"), width=1, dash="dash"),
                  annotation_text=f"Hạn {th.num(deadline_s)} s", annotation_font=dict(size=10, color=C("status.good")))
    span = max(60.0, float(np.nanmax(e.lag_last_label_s.fillna(0))) if len(e) else 60.0)
    for outcome, g in e.groupby("outcome", sort=False):
        color = C(OUTCOME_COLORS[outcome])
        lag = g.lag_first_alert_s.to_numpy(float)
        end = np.where(np.isnan(lag), np.minimum(g.lag_last_label_s.fillna(span).to_numpy(float), span), lag)
        for y, x1 in zip(g.row, end):
            fig.add_shape(type="line", x0=0, x1=x1, y0=y, y1=y, line=dict(color=color, width=2))
        fig.add_trace(go.Scatter(
            x=end, y=g.row, mode="markers", name=outcome,
            marker=dict(size=10, color=color, symbol="circle" if outcome in ("Kịp", "Trễ") else "x"),
            customdata=np.c_[g.fault_s, g.operating_mode],
            hovertemplate=("%{y}<br>" + outcome + (": %{x:.1f} s sau khởi phát" if outcome in ("Kịp", "Trễ")
                                                   else "") + "<br>Sự cố kéo dài %{customdata[0]:.0f} s · "
                           "%{customdata[1]}<extra></extra>"),
        ))
    fig.update_xaxes(title="Giây từ khởi phát sự cố", rangemode="tozero")
    fig.update_yaxes(categoryorder="array", categoryarray=list(e.row)[::-1], tickfont=dict(size=10))
    return _flush(fig)


def motor_meter_chart(by_motor: pd.DataFrame, column: str, title: str,
                      fmt: Callable[[Any], str], accent: str) -> go.Figure:
    """Danh sách đo (meter list): một thanh mỗi động cơ, xếp theo mã động cơ, cùng thang."""
    fig = _fig(title, height=230)
    fig.add_trace(go.Bar(y=[f"ĐC{m}" for m in by_motor.motor_id], x=by_motor[column], orientation="h",
                         marker=dict(color=accent, cornerradius=4),
                         text=[_vn(fmt, v) if pd.notna(v) else "—" for v in by_motor[column]], cliponaxis=False,
                         textposition="outside", textfont=dict(color=C("ink.secondary"), size=11),
                         hovertemplate="%{y}: %{text}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    top = float(np.nanmax(by_motor[column])) if by_motor[column].notna().any() else 1.0
    fig.update_xaxes(range=[0, max(top, 1e-9) * 1.18], showticklabels=False)  # chừa chỗ cho nhãn
    fig.update_layout(showlegend=False, margin=dict(l=48, r=16, t=40, b=16))
    return _flush(fig)


# --------------------------------------------------------------------------- #
# Trang 5 — Xu thế & dự báo
# --------------------------------------------------------------------------- #
def animated_session_chart(frames: pd.DataFrame) -> go.Figure:
    """Biểu đồ động theo thời gian: mỗi khung là một phiên (theo thứ tự ngày giờ).

    Thanh = nhiệt cao nhất / giới hạn của mỗi động cơ; màu = mức cao nhất trong phiên.
    """
    sessions = list(dict.fromkeys(frames.session_id))
    motors = sorted(frames.motor_id.unique())

    def bars(sid: str) -> go.Bar:
        g = frames[frames.session_id == sid].set_index("motor_id").reindex(motors)
        colors = [C(f"status.{engine.LEVEL_CODES[int(v)]}") if pd.notna(v) and v > 0 else C("chart.deemphasis")
                  for v in g.level_max]
        return go.Bar(x=[f"ĐC{m}" for m in motors], y=g.pct_of_limit, marker=dict(color=colors, cornerradius=4),
                      customdata=np.c_[g.temp_max, g.temp_limit, g.level_max.fillna(0).map(th.level_text)],
                      text=[th.pct(v) for v in g.pct_of_limit], textposition="outside",
                      textfont=dict(color=C("ink.secondary"), size=11),
                      hovertemplate="%{x}: %{customdata[0]:.0f}/%{customdata[1]:.0f} °C<br>%{customdata[2]}<extra></extra>")

    def label(sid: str) -> str:
        row = frames[frames.session_id == sid].iloc[0]
        return f"{sid[6:8]}/{sid[4:6]} {sid[9:11]}h · {row.operating_mode}"

    fig = _fig(height=380)
    fig.add_trace(bars(sessions[0]))
    fig.frames = [go.Frame(data=[bars(s)], name=s, layout=go.Layout(title_text=label(s))) for s in sessions]
    _hline(fig, y=1, line=dict(color=C("status.critical"), width=1.5, dash="dash"),
                  annotation_text="Giới hạn", annotation_font=dict(color=C("status.critical"), size=11))
    fig.update_yaxes(title="Nhiệt cao nhất / giới hạn", tickformat=".0%", range=[0, 1.25])
    fig.update_layout(
        title=dict(text=label(sessions[0]), x=0, font=dict(size=14)), showlegend=False,
        margin=dict(l=56, r=16, t=48, b=96),
        updatemenus=[dict(type="buttons", direction="left", x=0, y=-0.18, xanchor="left", showactive=False,
                          bgcolor=C("surface.raised"), font=dict(color=C("ink.primary")),
                          buttons=[dict(label="▶ Phát", method="animate",
                                        args=[None, dict(frame=dict(duration=700, redraw=True),
                                                         transition=dict(duration=300), fromcurrent=True)]),
                                   dict(label="❚❚ Dừng", method="animate",
                                        args=[[None], dict(frame=dict(duration=0), mode="immediate")])])],
        sliders=[dict(active=0, x=0.2, len=0.8, y=-0.12, currentvalue=dict(visible=False),
                      font=dict(color=C("ink.secondary"), size=9), bgcolor=C("surface.raised"),
                      steps=[dict(method="animate", label=f"{s[6:8]}/{s[4:6]} {s[9:11]}h", args=[[s], dict(mode="immediate",
                              frame=dict(duration=0, redraw=True))]) for s in sessions])],
    )
    return _flush(fig)


def daily_heatmap(daily: pd.DataFrame, value: str, title: str, fmt: str | Callable[[Any], str],
                  scale: list[str], zmid: float | None = None, colorbar_fmt: str | None = None) -> go.Figure:
    pv = daily.pivot(index="motor_id", columns="day", values=value)
    days = [pd.Timestamp(d).strftime("%d/%m") for d in pv.columns]
    text = [[_vn(fmt, v) if pd.notna(v) else "" for v in row] for row in pv.to_numpy()]
    fig = _fig(title, height=290)
    fig.add_trace(go.Heatmap(z=pv.to_numpy(), x=days, y=[f"ĐC{m}" for m in pv.index], colorscale=scale,
                             zmid=zmid, text=text, texttemplate="%{text}", textfont=dict(size=11),
                             xgap=2, ygap=2, colorbar=dict(thickness=10, tickfont=dict(color=C("ink.secondary")),
                                                         tickformat=colorbar_fmt),
                             hovertemplate="%{y} · %{x}: %{text}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(type="category")
    return _flush(fig)


def daily_trend_chart(daily: pd.DataFrame, motor_id: int) -> go.Figure:
    """Nhiệt trung bình theo ngày của một động cơ + đường xu thế tuyến tính (OLS)."""
    g = daily[daily.motor_id == motor_id].sort_values("day")
    fig = _fig(height=260)
    x = pd.to_datetime(g.day)
    fig.add_trace(go.Scatter(x=x, y=g.temp_mean, mode="lines+markers", name="Trung bình ngày",
                             line=dict(color=th.motor_color(motor_id), width=2), marker=dict(size=8),
                             hovertemplate="%{x|%d/%m}: %{y:.1f} °C<extra></extra>"))
    if len(g) >= 3:
        days = (x - x.min()).dt.days.to_numpy(float)
        slope, icept = np.polyfit(days, g.temp_mean.to_numpy(float), 1)
        fig.add_trace(go.Scatter(x=x, y=icept + slope * days, mode="lines", name="Xu thế",
                                 line=dict(color=C("ink.secondary"), width=1.4, dash="dash"),
                                 hovertemplate=f"Xu thế {slope * 30:+.1f} °C/tháng<extra></extra>"))
    fig.update_yaxes(title="°C")
    fig.update_xaxes(tickformat="%d/%m", hoverformat="%d/%m/%Y")
    return _flush(fig)


def hourly_chart(hourly: pd.DataFrame, motor_ids: list[int]) -> go.Figure:
    fig = _fig(height=260, hovermode="x unified")
    for m in motor_ids:
        g = hourly[hourly.motor_id == m]
        fig.add_trace(go.Scatter(x=g.hour, y=g.temp_mean, mode="lines+markers", name=f"ĐC{m}",
                                 line=dict(color=th.motor_color(m), width=2), marker=dict(size=8),
                                 hovertemplate=f"ĐC{m}: %{{y:.1f}} °C<extra></extra>"))
    fig.update_xaxes(title="Giờ bắt đầu phiên", dtick=1, ticksuffix="h")
    fig.update_yaxes(title="Nhiệt trung bình °C")
    return _flush(fig)


def mode_box_chart(modes: pd.DataFrame) -> go.Figure:
    """Khoảng cách tới giới hạn theo chế độ vận hành (gộp 6 động cơ, cùng một thang)."""
    fig = _fig(height=300)
    order = modes.groupby("operating_mode").headroom.median().sort_values(ascending=False).index
    for mode in order:
        g = modes[modes.operating_mode == mode]
        fig.add_trace(go.Box(y=g.headroom, name=mode, marker=dict(color=C("chart.forecast"), size=3),
                             line=dict(color=C("chart.forecast"), width=1.4), boxpoints=False,
                             fillcolor=_rgba(C("chart.forecast"), 0.2),
                             hovertemplate=mode + "<extra></extra>"))
    _hline(fig, y=0, line=dict(color=C("status.critical"), width=1.2, dash="dash"))
    fig.update_yaxes(title="°C so với giới hạn (mỗi giây)")
    fig.update_layout(showlegend=False)
    return _flush(fig)


def forecast_quality_chart(fq: pd.DataFrame) -> go.Figure:
    """MAE dự báo vs mốc "giữ nguyên" theo động cơ (hai series, ghi tên trực tiếp)."""
    per = fq[fq.motor_id.notna()]
    labels = [f"ĐC{int(m)}" for m in per.motor_id]
    fig = _fig(height=280, barmode="group", bargap=0.35, bargroupgap=0.08)
    fig.add_trace(go.Bar(x=labels, y=per.mae, name="Holt damped", marker=dict(color=C("chart.forecast"), cornerradius=4),
                         hovertemplate="%{x}: MAE %{y:.2f} °C<extra>Holt</extra>"))
    fig.add_trace(go.Bar(x=labels, y=per.mae_naive, name="Giữ nguyên (mốc)",
                         marker=dict(color=C("chart.deemphasis"), cornerradius=4),
                         hovertemplate="%{x}: MAE %{y:.2f} °C<extra>Giữ nguyên</extra>"))
    fig.update_yaxes(title=f"Sai số tuyệt đối TB ({int(per.horizon_s.iloc[0])} s tới), °C")
    return _flush(fig)


# --------------------------------------------------------------------------- #
# Trang 6 — Sức khỏe động cơ
# --------------------------------------------------------------------------- #
def pareto_chart(labels: list[str], values: np.ndarray, title: str, color: str, fmt: str = "{:,.0f}") -> go.Figure:
    """Thanh xếp hạng giảm dần; % tích lũy ghi ở nhãn (không dùng trục kép)."""
    values = np.asarray(values, float)
    cum = np.cumsum(values) / values.sum() if values.sum() else np.zeros_like(values)
    fig = _fig(title, height=300)
    fig.add_trace(go.Bar(x=labels, y=values, marker=dict(color=color, cornerradius=4),
                         text=[f"{_vn(fmt, v)}<br><span style='font-size:10px'>Σ {th.pct(c)}</span>"
                               for v, c in zip(values, cum)],
                         textposition="outside", textfont=dict(color=C("ink.secondary"), size=11),
                         hovertemplate="%{x}: %{y:,.0f}<extra></extra>"))
    cut = int(np.searchsorted(cum, 0.8)) if values.sum() else -1
    if 0 <= cut < len(labels) - 1:
        _vline(fig, x=cut + 0.5, line=dict(color=C("ink.secondary"), width=1, dash="dot"),
                      annotation_text="80 %", annotation_font=dict(size=10, color=C("ink.secondary")))
    fig.update_yaxes(range=[0, values.max() * 1.3 if len(values) else 1])
    fig.update_layout(showlegend=False)
    return _flush(fig)


def correlation_heatmap(corr: pd.DataFrame) -> go.Figure:
    cols = {"r_temp_volt": "Nhiệt–Điện áp", "r_temp_pos": "Nhiệt–Vị trí", "r_temp_dpos": "Nhiệt–|Δ vị trí|",
            "r_volt_pos": "Điện áp–Vị trí", "r_volt_dpos": "Điện áp–|Δ vị trí|"}
    z = corr[list(cols)].to_numpy(float)
    scale = [[0, "#1757ac"], [0.5, "#383838"], [1, "#dc3c3d"]]
    fig = _fig(height=280)
    fig.add_trace(go.Heatmap(z=z, x=list(cols.values()), y=[f"ĐC{m}" for m in corr.motor_id], zmin=-1, zmax=1,
                             colorscale=scale, xgap=2, ygap=2, text=np.vectorize(lambda v: th.num(v, 2))(z),
                             texttemplate="%{text}", textfont=dict(size=11),
                             colorbar=dict(thickness=10, tickfont=dict(color=C("ink.secondary"))),
                             hovertemplate="%{y} · %{x}: r = %{text}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    return _flush(fig)


def session_motor_heatmap(df: pd.DataFrame, value: str, title: str, scale: list[str], fmt: str) -> go.Figure:
    pv = df.pivot(index="session_id", columns="motor_id", values=value).sort_index(ascending=False)
    text = [[_vn(fmt, v) if pd.notna(v) and v else "" for v in row] for row in pv.to_numpy()]
    fig = _fig(title, height=max(360, 18 * len(pv) + 80))
    fig.add_trace(go.Heatmap(z=pv.to_numpy(), x=[f"ĐC{m}" for m in pv.columns],
                             y=[f"{s[6:8]}/{s[4:6]} {s[9:]}" for s in pv.index], colorscale=scale,
                             text=text, texttemplate="%{text}", textfont=dict(size=10), xgap=2, ygap=2,
                             colorbar=dict(thickness=10, tickfont=dict(color=C("ink.secondary"))),
                             hovertemplate="%{y} · %{x}: %{z}<extra></extra>"))
    fig.update_yaxes(tickfont=dict(size=10))
    return _flush(fig)


# --------------------------------------------------------------------------- #
# Trang 7 — Chất lượng dữ liệu
# --------------------------------------------------------------------------- #
def before_after_chart(df: pd.DataFrame) -> go.Figure:
    fig = _fig(height=300, hovermode="x unified")
    fig.add_trace(go.Scatter(x=df.elapsed_s, y=df.raw, mode="lines", name="Trước: giá trị thô",
                             line=dict(color=C("status.critical"), width=1)))
    fig.add_trace(go.Scatter(x=df.elapsed_s, y=df.cleaned, mode="lines", name="Sau: bỏ giá trị lỗi",
                             line=dict(color=C("chart.forecast"), width=2), connectgaps=False))
    bad = df[df.temp_out_of_range.fillna(False) | df.temp_spike.fillna(False)]
    fig.add_trace(go.Scatter(x=bad.elapsed_s, y=bad.raw.clip(upper=110), mode="markers", name="Mẫu bị gắn cờ",
                             marker=dict(color=C("status.critical"), size=9, symbol="x")))
    fig.update_yaxes(title="°C", range=[max(0, df.cleaned.min() - 5), min(115, df.raw.max() + 5)])
    fig.update_xaxes(title="Giây trong phiên")
    return _flush(fig)


# --------------------------------------------------------------------------- #
# Trang Điều hành — bản sao số
# --------------------------------------------------------------------------- #
DECISION_COLORS = {"wait": "status.normal", "recommended": "chart.forecast", "other": "status.watch"}


def decision_chart(trace: pd.DataFrame, limit: float, now: float, paths: dict[str, pd.DataFrame],
                   show: list[str], recommended: str, labels: dict[str, str], actions: list | None = None,
                   span_s: float = 180.0) -> go.Figure:
    """Quá khứ quan sát (trái mốc 0) và dải dự báo P10–P90 của vài phương án (phải mốc 0).

    Chỉ nhấn phương án được khuyến nghị (xanh, dày); "giữ nguyên" xám làm mốc so sánh; phương
    án người dùng chọn xem thêm màu vàng. Lệnh đã ra vẽ thành vạch dọc có nhãn.
    """
    fig = _fig(height=380, hovermode="x unified")
    t = trace.t.to_numpy() - now
    _shade_levels(fig, level_runs(t, trace.level.to_numpy()))
    _hline(fig, y=limit, line=dict(color=C("status.critical"), width=1.5, dash="dash"),
                  annotation_text=f"Giới hạn {_vn('{:.0f}', limit)} °C", annotation_position="top left",
                  annotation_font=dict(color=C("status.critical"), size=11))
    g = trace[trace.valid]
    sec = g.groupby(np.floor(g.t)).temperature.median()
    fig.add_trace(go.Scatter(x=sec.index - now, y=sec.to_numpy(), mode="lines", name="Đo được",
                             line=dict(color=C("ink.primary"), width=2),
                             hovertemplate="Đo: %{y:.0f} °C<extra></extra>"))
    order = [a for a in show if a != recommended] + ([recommended] if recommended in show else [])
    for a in order:
        p = paths.get(a)
        if p is None:
            continue
        key = "recommended" if a == recommended else "wait" if a == "wait" else "other"
        color = C(DECISION_COLORS[key])
        x = p.sec.to_numpy() - now
        fig.add_trace(go.Scatter(x=np.r_[x, x[::-1]], y=np.r_[p.p90, p.p10[::-1]], fill="toself",
                                 fillcolor=_rgba(color, 0.18 if key == "recommended" else 0.10),
                                 line=dict(width=0), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=x, y=p.p50, mode="lines", name=labels.get(a, a),
                                 line=dict(color=color, width=3 if key == "recommended" else 1.6,
                                           dash="solid" if key == "recommended" else "dot"),
                                 hovertemplate=f"{labels.get(a, a)}: %{{y:.1f}} °C<extra></extra>"))
    for r in actions or []:
        x = r.t_cmd - now
        if -span_s <= x <= 0:
            _vline(fig, x=x, line=dict(color=C("ink.secondary"), width=1, dash="dot"))
            _annotate(fig, x=x, y=1, yref="paper", text=labels.get(r.action, r.action), showarrow=False,
                               xanchor="left", xshift=3, yanchor="top", font=dict(color=C("ink.secondary"), size=10))
    _vline(fig, x=0, line=dict(color=C("chart.axis"), width=1))
    horizon = max((float(p.sec.max() - now) for p in paths.values()), default=60.0)
    fig.update_xaxes(title="Giây so với hiện tại (âm: đã qua · dương: dự báo)", range=[-span_s, horizon * 1.05],
                     ticksuffix=" s")
    fig.update_yaxes(title="Nhiệt độ (°C)")
    fig.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
    return _flush(fig)
