"""Thành phần giao diện dạng HTML (băng trạng thái, ô động cơ, thẻ KPI, sparkline).

Hàm `*_html` thuần (trả chuỗi) để kiểm thử; hàm không có hậu tố vẽ ra Streamlit.
Mọi trạng thái luôn có icon + chữ + màu (mã hóa dư, an toàn mù màu).
"""

from __future__ import annotations

import base64
import html
from collections.abc import Sequence

import numpy as np

from src.dashboard import theme as th
from src.live import engine
from src.live.engine import MotorSnapshot

# Icon dạng ký tự cho HTML (Material Symbols chỉ có trong widget Streamlit).
LEVEL_GLYPH = {0: "✓", 1: "◉", 2: "▲", 3: "🔥", 4: "⊘"}


def css() -> str:
    c = th.color
    return f"""
<style>
  .block-container {{ padding-top: 3.2rem; padding-bottom: 2rem; }}
  [data-testid="stMetricValue"] {{ font-variant-numeric: tabular-nums; }}
  .pm-card {{ background:{c('surface.card')}; border:1px solid {c('surface.border')}; border-radius:10px;
             padding:12px 14px; position:relative; height:100%; }}
  .pm-tile {{ min-height:196px; }}
  .pm-tile .head span:first-child {{ white-space:nowrap; }}
  .pm-banner {{ display:flex; align-items:center; gap:18px; padding:14px 20px; border-radius:10px;
               margin-bottom:12px; }}
  .pm-banner .hero {{ font-size:56px; font-weight:700; line-height:1; font-variant-numeric:tabular-nums; }}
  .pm-banner .t1 {{ font-size:18px; font-weight:700; }} .pm-banner .t2 {{ font-size:13px; opacity:.85; }}
  .pm-banner .right {{ margin-left:auto; text-align:right; font-size:13px; opacity:.9; }}
  .pm-tile .head {{ display:flex; justify-content:space-between; align-items:center; gap:6px;
                   color:{c('ink.secondary')}; font-size:12px; }}
  .pm-tile .val {{ font-size:40px; font-weight:700; line-height:1.1; margin:6px 0 2px;
                  font-variant-numeric:tabular-nums; }}
  .pm-tile .val small {{ font-size:15px; font-weight:500; color:{c('ink.secondary')}; }}
  .pm-tile .meta {{ display:flex; justify-content:space-between; color:{c('ink.secondary')}; font-size:12px;
                   font-variant-numeric:tabular-nums; }}
  .pm-tile .meta b {{ color:{c('ink.primary')}; font-weight:600; }}
  .pm-new {{ position:absolute; top:-9px; right:10px; background:{c('ink.primary')}; color:#0b0b0b;
            font-size:10px; font-weight:700; padding:1px 6px; border-radius:4px; letter-spacing:.04em; }}
  .pm-pill {{ display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:999px;
             font-size:12px; font-weight:600; white-space:nowrap; }}
  .pm-kpi .lab {{ color:{c('ink.secondary')}; font-size:12px; }}
  .pm-kpi .num {{ font-size:32px; font-weight:700; line-height:1.15; font-variant-numeric:tabular-nums; }}
  .pm-kpi .sub {{ color:{c('ink.secondary')}; font-size:12px; }}
  .pm-feed {{ display:flex; gap:10px; align-items:center; padding:7px 0;
             border-bottom:1px solid {c('surface.border')}; font-size:13px; }}
  .pm-feed .when {{ margin-left:auto; color:{c('ink.secondary')}; font-variant-numeric:tabular-nums; font-size:12px; }}
  .pm-foot {{ color:{c('ink.muted')}; font-size:11px; margin-top:24px; border-top:1px solid {c('surface.border')};
             padding-top:8px; }}
  .pm-table {{ width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; }}
  .pm-table th {{ color:{c('ink.secondary')}; font-weight:500; padding:8px 10px; border-bottom:1px solid {c('surface.border')}; }}
  .pm-table td {{ padding:8px 10px; border-bottom:1px solid {c('surface.border')}; }}
  .pm-table tr:first-child td {{ font-weight:700; }}
  .pm-q {{ font-size:15px; font-weight:600; margin:6px 0 2px; }}
</style>"""


def pill_html(level: int) -> str:
    m = th.level_meta(level)
    if m["code"] in ("normal", "offline"):
        style = f"color:{m['color']}; border:1px {'dashed' if m['code'] == 'offline' else 'solid'} {m['color']};"
    else:
        style = f"background:{m['color']}; color:{m['ink']};"
    return f'<span class="pm-pill" style="{style}">{LEVEL_GLYPH[level]} {html.escape(m["label"])}</span>'


def sparkline_svg(values: Sequence[float], stroke: str, limit: float | None = None,
                  width: int = 160, height: int = 34) -> str:
    """Sparkline SVG nhẹ (không cần Plotly mỗi giây); vạch đứt = giới hạn. Trả về chuỗi <svg>."""
    v = np.asarray([x for x in values if x is not None and np.isfinite(x)], float)
    if len(v) < 2:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"></svg>'
    lo = min(v.min(), limit if limit is not None else v.min()) - 0.5
    hi = max(v.max(), limit if limit is not None else v.max()) + 0.5
    xs = np.linspace(1, width - 1, len(v))
    ys = height - 2 - (v - lo) / (hi - lo) * (height - 4)
    points = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    ref = ""
    if limit is not None:
        y = height - 2 - (limit - lo) / (hi - lo) * (height - 4)
        ref = (f'<line x1="0" x2="{width}" y1="{y:.1f}" y2="{y:.1f}" stroke="{th.color("status.critical")}" '
               f'stroke-width="1" stroke-dasharray="3 3" opacity=".7"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" preserveAspectRatio="none">{ref}<polyline points="{points}" '
            f'fill="none" stroke="{stroke}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')


def sparkline_img(values: Sequence[float], stroke: str, limit: float | None = None) -> str:
    """Sparkline dưới dạng <img> data-URI: st.html (DOMPurify) lọc bỏ thẻ <svg> trực tiếp."""
    data = base64.b64encode(sparkline_svg(values, stroke, limit).encode("utf-8")).decode("ascii")
    return (f'<img alt="Nhiệt 60 s gần nhất" src="data:image/svg+xml;base64,{data}" '
            f'style="width:100%; height:34px; display:block; margin:4px 0">')


def tile_html(snap: MotorSnapshot, history: Sequence[float], eta_show_s: float, is_new: bool = False) -> str:
    m = th.level_meta(snap.level)
    border = "" if snap.level == engine.NORMAL else \
        f"border-left:6px {'dashed' if snap.level == engine.OFFLINE else 'solid'} {m['color']};"
    stroke = th.color("chart.deemphasis") if snap.level == engine.NORMAL else th.motor_color(snap.motor_id)
    offline = snap.level == engine.OFFLINE
    value = "—" if offline or np.isnan(snap.temperature) else th.num(snap.temperature)
    if offline and np.isfinite(snap.age_s) and snap.age_s >= 1:
        age = f"{th.num(snap.age_s, 0)} s không có mẫu"
    elif offline:
        age = "Giá trị đo ngoài khoảng"
    else:
        age = f"Giới hạn <b>{th.num(snap.limit)}</b>"
    new = '<span class="pm-new">MỚI</span>' if is_new else ""
    return (
        f'<div class="pm-card pm-tile" style="{border}">{new}'
        f'<div class="head"><span>ĐC {snap.motor_id}</span>{pill_html(snap.level)}</div>'
        f'<div class="val">{value}<small> °C</small></div>'
        f'{sparkline_img(history, stroke, snap.limit)}'
        f'<div class="meta"><span title="Mức tăng nhiệt 5 s">Δ <b>{th.rise(snap.rise)}</b></span>'
        f'<span>{"↘ đang hạ mức" if snap.cooling else ""}</span></div>'
        f'<div class="meta"><span title="Dự báo thời gian đến giới hạn (tham khảo)">ETA <b>'
        f'{th.eta(snap.eta_s, eta_show_s)}</b></span><span>{age}</span></div>'
        f'</div>'
    )


def banner_html(snaps: Sequence[MotorSnapshot], shift_clock: str, context: str) -> str:
    """Băng trên cùng: số động cơ cần chú ý (hero) và mức cao nhất — đọc trong 1 giây."""
    worst = min(snaps, key=lambda s: engine.priority(s.level)) if snaps else None
    need = [s for s in snaps if s.level != engine.NORMAL]
    if worst is None or worst.level == engine.NORMAL:
        bg, ink = th.color("surface.card"), th.color("ink.primary")
        t1, t2 = "Mọi động cơ bình thường", "Không cần thao tác"
    else:
        m = th.level_meta(worst.level)
        bg, ink = m["color"], m["ink"]
        if worst.level not in engine.ALARM_LEVELS:
            # Theo dõi / Mất tín hiệu: không tô kín cả băng (chống mỏi báo động) — viền + chữ màu.
            bg, ink = th.color("surface.card"), m["color"]
        who = ", ".join(str(s.motor_id) for s in sorted(need, key=lambda s: engine.priority(s.level)))
        t1 = f"{LEVEL_GLYPH[worst.level]} {m['label']} — động cơ {worst.motor_id}"
        t2 = f"Cần chú ý: động cơ {who}"
    edge = th.color("surface.border") if worst is None or worst.level == engine.NORMAL \
        else th.level_meta(worst.level)["color"]
    return (f'<div class="pm-banner" style="background:{bg}; color:{ink}; border:1px solid {edge}; '
            f'border-left:8px solid {edge}">'
            f'<span class="hero">{len(need)}</span><div><div class="t1">{html.escape(t1)}</div>'
            f'<div class="t2">{html.escape(t2)}</div></div>'
            f'<div class="right">Ca {shift_clock}<br>{html.escape(context)}</div></div>')


def kpi_html(label: str, value: str, sub: str = "", accent: str | None = None) -> str:
    color = f"color:{accent};" if accent else ""
    return (f'<div class="pm-card pm-kpi"><div class="lab">{html.escape(label)}</div>'
            f'<div class="num" style="{color}">{html.escape(value)}</div>'
            f'<div class="sub">{html.escape(sub)}</div></div>')


def feed_row_html(level: int, motor_id: int, text: str, when: str, acked: bool) -> str:
    ack = f'<span style="color:{th.color("status.good")}">✔</span>' if acked else ""
    return (f'<div class="pm-feed">{pill_html(level)}<span>Động cơ {motor_id} · {html.escape(text)}</span>'
            f'{ack}<span class="when">{html.escape(when)}</span></div>')


def footer_html(audit: dict, source: str) -> str:
    built = audit.get("built_at")
    built_txt = built.strftime("%d/%m/%Y %H:%M UTC") if hasattr(built, "strftime") else "—"
    return (f'<div class="pm-foot">Nguồn: {html.escape(source)} · Kho build {built_txt} · commit '
            f'{html.escape(str(audit.get("git_commit", "—")))} · {th.count(audit.get("rows_loaded"))} mẫu · '
            f'SQL {html.escape(str(audit.get("sql_hash", ""))[:8])}</div>')


def bar_cell_html(value: float, top: float, text: str, color: str) -> str:
    """Ô bảng có thanh ngang (cùng thang trong cột) + số đã định dạng VN."""
    share = 0.0 if not top or not np.isfinite(value) else max(0.0, min(1.0, value / top))
    return (f'<div style="display:flex;align-items:center;gap:8px"><div style="flex:1;height:6px;border-radius:3px;'
            f'background:{th.color("surface.border")}"><div style="width:{share * 100:.0f}%;height:6px;'
            f'border-radius:3px;background:{color}"></div></div><span style="min-width:52px;text-align:right">'
            f'{html.escape(text)}</span></div>')


def table_html(headers: Sequence[str], rows: Sequence[Sequence[str]], align: Sequence[str] | None = None) -> str:
    """Bảng HTML gọn (ô đã là HTML an toàn do hàm gọi tạo ra); số căn phải, chữ số đều (tabular)."""
    align = align or ["left"] * len(headers)
    head = "".join(f'<th style="text-align:{a}">{html.escape(h)}</th>' for h, a in zip(headers, align))
    body = "".join("<tr>" + "".join(f'<td style="text-align:{a}">{c}</td>' for c, a in zip(r, align)) + "</tr>"
                   for r in rows)
    return f'<table class="pm-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
