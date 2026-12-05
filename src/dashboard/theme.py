"""Token thiết kế (docs/design/design-tokens.json) và định dạng số kiểu Việt Nam.

Hàm thuần, không import Streamlit: kiểm thử được và dùng chung cho Plotly lẫn HTML.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from typing import Any

from src.live import engine
from src.paths import PROJECT_ROOT

TOKENS_FILE = PROJECT_ROOT / "docs" / "design" / "design-tokens.json"


@lru_cache(maxsize=1)
def tokens() -> dict[str, Any]:
    return json.loads(TOKENS_FILE.read_text(encoding="utf-8"))


def color(path: str) -> str:
    """`color("status.alert")` → "#f18a59"."""
    node: Any = tokens()["color"]
    for part in path.split("."):
        node = node[part]
    return node


def motor_color(motor_id: int) -> str:
    return color(f"motor.{int(motor_id)}")


def level_code(level: int) -> str:
    return engine.LEVEL_CODES[int(level)]


def level_meta(level: int) -> dict[str, Any]:
    """label, icon (Material), color, ink (chữ trên nền màu) của một mức."""
    code = level_code(level)
    meta = dict(tokens()["status_meta"][code])
    meta["color"] = color(f"status.{code}")
    meta["ink"] = color("ink.on_warning") if code == "watch" else color("ink.on_fill")
    meta["code"] = code
    return meta


LEVEL_SYMBOL = {0: "✓", 1: "◉", 2: "▲", 3: "🔥", 4: "⊘"}   # cho bảng (không render được icon)


def level_text(level: int) -> str:
    return f"{LEVEL_SYMBOL[int(level)]} {level_meta(level)['label']}"


# --------------------------------------------------------------------------- #
# Định dạng số (dấu chấm phân nghìn, dấu phẩy thập phân)
# --------------------------------------------------------------------------- #
def _missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))


def num(v: Any, digits: int = 0) -> str:
    if _missing(v):
        return "—"
    text = f"{float(v):,.{digits}f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def count(v: Any) -> str:
    return num(v, 0)


def pct(v: Any) -> str:
    """Tỷ lệ 0–1 → "12 %"; dưới 10 % hoặc sát 100 % giữ một chữ số (99,7 % không bị làm tròn thành 100 %)."""
    if _missing(v):
        return "—"
    p = 100 * float(v)
    if p == 0 or p == 100 or 10 <= abs(p) < 99.5:
        return f"{num(p, 0)} %"
    if 99.5 <= p < 100:
        # Làm tròn thường; nếu chạm 100 thì cắt ở 2 chữ số (không báo 100 % khi còn mẫu lỗi).
        if round(p, 1) < 100:
            return f"{num(p, 1)} %"
        return f"{num(math.floor(p * 100) / 100, 2)} %"
    return f"{num(p, 1)} %"


def temp(v: Any) -> str:
    return "—" if _missing(v) else f"{num(v, 0)} °C"


def rise(v: Any, lookback_s: float = 5) -> str:
    if _missing(v):
        return "—"
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    return f"{sign}{num(abs(v), 1)} °C/{num(lookback_s)} s"


def duration(seconds: Any) -> str:
    if _missing(seconds):
        return "—"
    s = float(seconds)
    if s < 60:
        return f"{num(s, 0 if s >= 10 else 1)} s"
    if s < 3600:
        m, r = divmod(round(s), 60)
        return f"{m} ph {r:02d} s" if r else f"{m} ph"
    return f"{num(s / 3600, 1)} giờ"


def clock(seconds: Any) -> str:
    """Giây tính từ đầu ca → "01:02:03"."""
    if _missing(seconds):
        return "—"
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def eta(seconds: Any, show_s: float) -> str:
    """ETA đến giới hạn: "Đã vượt", "≈ 45 s" hoặc "—" (không chạm trong tầm hiển thị)."""
    if _missing(seconds) or seconds > show_s:
        return "—"
    return "Đã vượt" if seconds <= 0 else f"≈ {duration(seconds)}"


# --------------------------------------------------------------------------- #
# Plotly
# --------------------------------------------------------------------------- #
def plotly_layout(title: str | None = None, height: int = 320, **extra: Any) -> dict[str, Any]:
    """Layout tối dùng chung: lưới mảnh, chú giải ngang phía trên, hover thống nhất."""
    ink, ink2 = color("ink.primary"), color("ink.secondary")
    axis = dict(gridcolor=color("chart.grid"), linecolor=color("chart.axis"), zeroline=False,
                tickfont=dict(color=ink2, size=11), title_font=dict(color=ink2, size=12))
    layout: dict[str, Any] = dict(
        height=height, paper_bgcolor=color("surface.card"), plot_bgcolor=color("surface.card"),
        font=dict(family=tokens()["font"]["family"], color=ink, size=13),
        margin=dict(l=56, r=16, t=48 if title else 16, b=40),
        xaxis=axis, yaxis=dict(axis),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
                    font=dict(color=ink2, size=11), bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor=color("surface.raised"), bordercolor=color("chart.axis"),
                        font=dict(color=ink, size=12)),
        separators=",.",
    )
    if title:
        layout["title"] = dict(text=title, x=0, xanchor="left", font=dict(size=15, color=ink))
    layout.update(extra)
    return layout
