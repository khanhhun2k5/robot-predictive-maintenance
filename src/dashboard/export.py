"""Xuất hình báo cáo tĩnh (PNG 300 dpi + PDF vector) từ đúng dữ liệu đang xem trên dashboard.

Theo skill scientific-figure-making: phông sans có dấu tiếng Việt, bỏ viền trên/phải, chú giải
không khung, PDF nhúng phông (src/reporting/style.py). Nền trắng để in; màu động cơ dùng bước
sáng `motor_light` của cùng palette với dashboard.
"""

from __future__ import annotations

import io
import threading
import zipfile
from collections.abc import Callable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.dashboard import theme as th
from src.reporting.style import PALETTE, publication_style

STATUS_LIGHT = {"good": "#3E8E41", "watch": "#E0A030", "critical": PALETTE["red"], "neutral": PALETTE["grey"]}


def _motor(m: int) -> str:
    return th.color(f"motor_light.{int(m)}")


def tradeoff_figure(kpi: pd.DataFrame, selected: float):
    fig, ax = plt.subplots(figsize=(5.2, 3.6))
    x = np.maximum(kpi.false_per_motor_hour.to_numpy(float), 0.08)
    ax.plot(x, kpi.recall_deadline, "-o", color=PALETTE["grey"], ms=5, lw=1.6)
    for xi, yi, t in zip(x, kpi.recall_deadline, kpi.threshold):
        ax.annotate(th.num(t, 1), (xi, yi), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=8,
                    color=PALETTE["grey"])
    sel = kpi.threshold == selected
    ax.plot(x[sel], kpi.recall_deadline[sel], "o", ms=11, color=PALETTE["blue"], mec="black", label=f"Ngưỡng {selected:g}")
    ax.set_xscale("log")
    ax.set_xlabel("Báo giả / giờ-động cơ")
    ax.set_ylabel("Sự cố cảnh báo kịp ≤ 15 s")
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_ylim(0, 1.05)
    ax.legend(loc="lower right")
    ax.set_title("Đánh đổi bắt kịp – báo giả theo ngưỡng")
    return fig


def lag_figure(episodes: pd.DataFrame, deadline_s: float):
    e = episodes.sort_values(["outcome", "lag_first_alert_s"], na_position="last").reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(5.6, 0.28 * len(e) + 1.2))
    colors = {"Kịp": STATUS_LIGHT["good"], "Trễ": STATUS_LIGHT["watch"], "Bỏ sót": STATUS_LIGHT["critical"],
              "Không rõ khởi phát": STATUS_LIGHT["neutral"]}
    span = max(60.0, float(e.lag_last_label_s.max() or 60))
    ax.axvspan(0, deadline_s, color=STATUS_LIGHT["good"], alpha=0.08, lw=0)
    for i, r in e.iterrows():
        end = r.lag_first_alert_s if pd.notna(r.lag_first_alert_s) else min(r.lag_last_label_s or span, span)
        ax.plot([0, end], [i, i], color=colors[r.outcome], lw=1.8)
        ax.plot(end, i, "o" if r.outcome in ("Kịp", "Trễ") else "x", color=colors[r.outcome], ms=6)
    ax.set_yticks(range(len(e)), [f"ĐC{r.motor_id} · {r.session_id[4:8]} #{r.episode_no}" for r in e.itertuples()],
                  fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("Giây từ khởi phát sự cố")
    handles = [plt.Line2D([], [], color=c, marker="o", lw=1.8, label=k) for k, c in colors.items()
               if k in set(e.outcome)]
    ax.legend(handles=handles, loc="lower right", fontsize=7)
    ax.set_title("Độ trễ cảnh báo từng sự cố")
    return fig


def daily_heatmap_figure(daily: pd.DataFrame, value: str, title: str, cmap: str = "Oranges"):
    pv = daily.pivot(index="motor_id", columns="day", values=value)
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    im = ax.imshow(pv.to_numpy(float), aspect="auto", cmap=cmap)
    ax.set_xticks(range(pv.shape[1]), [pd.Timestamp(d).strftime("%d/%m") for d in pv.columns], fontsize=8)
    ax.set_yticks(range(pv.shape[0]), [f"ĐC{m}" for m in pv.index])
    ax.grid(False)
    fig.colorbar(im, ax=ax, shrink=0.85)
    ax.set_title(title)
    return fig


def pareto_figure(labels: list[str], values: np.ndarray, title: str):
    values = np.asarray(values, float)
    cum = np.cumsum(values) / values.sum()
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(5.6, 4.4), sharex=True, height_ratios=[3, 1.3])
    ax.bar(labels, values, color=PALETTE["blue2"], edgecolor="black", lw=0.6)
    ax.set_ylabel("Số lần")
    ax.set_title(title)
    ax2.plot(labels, cum, "-o", color=PALETTE["red"], ms=4)
    ax2.axhline(0.8, color=PALETTE["grey"], ls="--", lw=0.8)
    ax2.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax2.set_ylabel("Tích lũy")
    ax2.tick_params(axis="x", rotation=30)
    return fig


_PYPLOT_LOCK = threading.Lock()


def figures_zip(builders: dict[str, Callable[[], plt.Figure]]) -> bytes:
    """Dựng từng hình trong phong cách báo cáo, lưu PNG + PDF vào một tệp zip (bytes).

    Trang gọi hàm này *lười* (`st.download_button(data=lambda: ...)`) — chỉ khi người dùng bấm tải, trên
    luồng riêng của Streamlit. pyplot dùng trạng thái toàn cục, nên khóa lại khi nhiều người tải cùng lúc.
    """
    buf = io.BytesIO()
    with _PYPLOT_LOCK, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf, publication_style():
        for name, build in builders.items():
            fig = build()
            for fmt in ("png", "pdf"):
                out = io.BytesIO()
                fig.savefig(out, format=fmt, dpi=300, bbox_inches="tight", pad_inches=0.05,
                            metadata={"Creator": None} if fmt == "pdf" else None)
                zf.writestr(f"{name}.{fmt}", out.getvalue())
            plt.close(fig)
    return buf.getvalue()
