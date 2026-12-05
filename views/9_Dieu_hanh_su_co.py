"""Trang Điều hành sự cố nhiệt — chạy trên bản sao số (mô phỏng hiệu chỉnh từ dữ liệu thật).

Trả lời ba câu hỏi của người trực ca:
1. Nóng *thoáng qua* (tự hết) hay *do hệ thống* (kéo dài, cần quyết định)?
2. Nên làm gì? — so sánh phương án bằng mô phỏng Monte Carlo, kèm rủi ro và chi phí.
3. Quyết định vừa rồi có hiệu quả không? — chấm sau 30 s: nhiệt tăng/giữ/giảm, tốt lên/tệ đi.
"""

import streamlit as st

from src.dashboard import cache, charts
from src.dashboard import components as ui
from src.dashboard import theme as th
from src.twin import advisor as adv
from src.twin.config import ACTION_LABELS, CAUSE_LABELS, CAUSES, TWIN
from src.twin.source import TwinSource

SPAN_S = 180.0
SHOWN_MAX_AGE_S = 30.0   # đánh giá đang hiển thị cũ hơn bấy nhiêu giây mô phỏng thì tính lại khi ra lệnh
STATUS_STYLE = {   # màu trạng thái + ký hiệu (mã hóa dư: không chỉ dựa vào màu)
    adv.STATUS_NORMAL: ("status.normal", "✓"),
    adv.STATUS_TRANSIENT: ("status.watch", "〰"),
    adv.STATUS_MONITOR: ("status.alert", "◉"),
    adv.STATUS_DECIDE: ("status.critical", "⚠"),
}
VERDICT_STYLE = {"pending": ("ink.secondary", "…"), "better": ("status.good", "▼"),
                 "same": ("status.watch", "■"), "worse": ("status.critical", "▲")}
PRIORITY = {adv.STATUS_DECIDE: 0, adv.STATUS_MONITOR: 1, adv.STATUS_TRANSIENT: 2, adv.STATUS_NORMAL: 3}

cache.page_header("Điều hành sự cố nhiệt",
                  "Nóng thoáng qua hay do hệ thống? Nên làm gì — và quyết định vừa rồi có hiệu quả không?")

if not isinstance(cache.source(), TwinSource):
    st.info("Trang này chạy trên **bản sao số** của 6 động cơ: mô phỏng nhiệt hiệu chỉnh từ các phiên đo thật, "
            "có sự cố ẩn (thoáng qua, quá tải, mất làm mát, ma sát) và phản ứng với lệnh của bạn.",
            icon=":material/science:")
    st.button("Bật chế độ mô phỏng", icon=":material/play_circle:", type="primary", on_click=cache.use_twin)
    st.stop()


def _status_card(m: int, a: adv.Assessment, focused: bool, limit: float) -> str:
    color_key, glyph = STATUS_STYLE[a.status]
    color = th.color(color_key)
    border = f"border:2px solid {color};" if focused else ""
    ctl = a.controls
    ctl_txt = "dừng" if ctl.stopped else f"tải {th.num(ctl.load * 100)} %" + (" · làm mát ↑" if ctl.g > 1 else "")
    return (f'<div class="pm-card" style="{border}padding:10px 12px">'
            f'<div style="display:flex;justify-content:space-between;font-size:12px;color:{th.color("ink.secondary")}">'
            f'<span>Động cơ {m}</span><span>{ctl_txt}</span></div>'
            f'<div style="font-size:30px;font-weight:700;font-variant-numeric:tabular-nums">{th.temp(a.features.t_raw)}'
            f'<small style="font-size:13px;color:{th.color("ink.secondary")}"> / {th.num(limit)}</small></div>'
            f'<div style="color:{color};font-size:12px;font-weight:600">{glyph} {a.status_label}</div></div>')


def _belief_html(belief: dict[str, float]) -> str:
    rows = []
    top = max(belief, key=belief.get)
    for c in CAUSES:
        color = th.color("chart.forecast") if c == top else th.color("chart.deemphasis")
        rows.append(f'<div style="display:flex;align-items:center;gap:8px;font-size:12px;margin:3px 0">'
                    f'<span style="width:110px">{CAUSE_LABELS[c]}</span>'
                    f'<span style="flex:1;background:{th.color("surface.raised")};border-radius:3px;height:10px">'
                    f'<span style="display:block;width:{belief[c] * 100:.0f}%;height:10px;border-radius:3px;'
                    f'background:{color}"></span></span><b style="width:38px;text-align:right">{th.pct(belief[c])}</b></div>')
    return "".join(rows)


def _options_table(a: adv.Assessment) -> str:
    rows = []
    for o in a.options.sort_values("loss").itertuples(index=False):
        star = "★ " if o.action == a.recommended else ""
        rows.append([f"{star}{o.label}", th.pct(o.p_exceed), th.duration(o.time_above_s),
                     f"{th.num(o.excess_c, 1)} °C", th.temp(o.t60),
                     th.pct(o.nb_risk) if o.action == "shift_load" else "—", th.num(o.cost), th.num(o.loss, 1)])
    return ui.table_html(["Phương án", f"P(vượt GH trong {th.num(TWIN.advisor.horizon_s)} s)", "Thời gian trên GH",
                          "Vượt GH trung bình", "Nhiệt sau 60 s", "Rủi ro ĐC cặp", "Chi phí", "Tổn thất kỳ vọng"],
                         rows, ["left", "right", "right", "right", "right", "right", "right", "right"])


def _log_table(src: TwinSource, now: float) -> tuple[str, dict]:
    rows, stats = [], {"better": 0, "same": 0, "worse": 0, "pending": 0, "followed": 0, "hit": 0, "judged": 0}
    for r, o in reversed(src.outcomes(now)):
        verdict = o.get("verdict", "pending")
        stats[verdict] += 1
        followed = r.advice.get("recommended") == r.action
        stats["followed"] += followed
        color_key, glyph = VERDICT_STYLE[verdict]
        band = r.advice.get("pred_eval")
        pred = f"{th.num(band[1])} °C ({th.num(band[0])}–{th.num(band[2])})" if band else "—"
        actual = th.temp(o.get("temp_after")) if verdict != "pending" else "—"
        truth = "—"
        if verdict != "pending":
            stats["judged"] += 1
            stats["hit"] += bool(o.get("prediction_hit"))
            kind = src.truth(r.motor_id, r.t_cmd)
            truth = CAUSE_LABELS.get(kind, "Không có lỗi hệ thống") if kind else "Không có lỗi hệ thống"
        rows.append([th.clock(r.t_cmd), f"ĐC{r.motor_id}", ACTION_LABELS[r.action],
                     "✓ theo" if followed else f"khác ({ACTION_LABELS.get(r.advice.get('recommended'), '—')})",
                     pred, actual,
                     (f'<span style="color:{th.color(color_key)};font-weight:600">{glyph} '
                      f'{adv.describe_outcome(r, o)}</span>'), truth])
    html = ui.table_html(["Lúc", "Động cơ", "Lệnh", "So với khuyến nghị", "Dự báo sau 30 s", "Thực tế",
                          "Kết quả", "Nguyên nhân thật (hồi cứu)"], rows,
                         ["left", "left", "left", "left", "right", "right", "left", "left"]) if rows else ""
    return html, stats


def _set_focus(motor_id: int) -> None:
    st.session_state["twin_focus"] = motor_id


def _command(motor_id: int, action: str) -> None:
    """Callback (chạy trước lần vẽ kế): đánh giá lại đúng lúc ra lệnh rồi gửi lệnh kèm ảnh chụp dự báo."""
    src = cache.source()
    if not isinstance(src, TwinSource):
        return
    now = src.now()
    session, shown = st.session_state.get("twin_shown", (None, None))
    # Dùng đúng đánh giá đang hiển thị (người điều hành quyết định dựa trên nó); chỉ tính lại khi khác ca,
    # khác động cơ, đã cũ, hoặc phương án được chọn không có trong đánh giá đó.
    if (shown is None or session != src.session_id or shown.motor_id != motor_id
            or abs(now - shown.now) > SHOWN_MAX_AGE_S or action not in shown.paths):
        shown = src.assess(motor_id, now, simulate=True)
    advice = shown.advice_for(action, at=now) if action in shown.paths else {"status": shown.status}
    src.act(motor_id, action, advice)
    st.toast(f"Động cơ {motor_id}: {ACTION_LABELS[action]} — chấm kết quả sau "
             f"{th.num(TWIN.advisor.eval_after_s)} s", icon=":material/send:")


@st.fragment(run_every=th.tokens()["motion"]["refresh_heavy_s"])
def live() -> None:
    src = cache.source()
    if not isinstance(src, TwinSource):
        st.rerun()
    now = src.now()
    quick = {m: src.assess(m, now, simulate=False) for m in src.motors}
    focus = st.session_state.get("twin_focus")
    worst = min(quick, key=lambda m: (PRIORITY[quick[m].status], m))
    if focus is None or (quick[focus].status == adv.STATUS_NORMAL and quick[worst].status != adv.STATUS_NORMAL):
        focus = worst                   # chỉ tự chuyển khi động cơ đang xem đã bình thường
    st.session_state["twin_focus"] = focus

    cols = st.columns(6, gap="small")
    for col, m in zip(cols, src.motors):
        with col:
            st.html(_status_card(m, quick[m], m == focus, src.cal.motor(m).limit))
            st.button("Xem", key=f"twin_go{m}", width="stretch", on_click=_set_focus, args=(m,),
                      type="primary" if quick[m].status == adv.STATUS_DECIDE else "secondary")

    a = src.assess(focus, now)
    st.session_state["twin_shown"] = (src.session_id, a)
    p = src.cal.motor(focus)
    trace = src.traces(now, SPAN_S)
    trace = trace[trace.motor_id == focus]
    show = ["wait", a.recommended]
    compare = st.session_state.get("twin_compare")
    if compare in a.paths and compare not in show:
        show.append(compare)

    left, right = st.columns([3, 2], gap="medium")
    with left:
        st.markdown(f'<div class="pm-q">Động cơ {focus}: đã qua 3 phút và dự báo {th.num(TWIN.advisor.horizon_s)} s '
                    f'theo từng phương án (dải P10–P90)</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.decision_chart(trace, p.limit, now, a.paths, show, a.recommended, ACTION_LABELS,
                                              [r for r in src.plant.actions if r.motor_id == focus], SPAN_S),
                        width="stretch", config={"displayModeBar": False})
    with right:
        color_key, glyph = STATUS_STYLE[a.status]
        f = a.features
        st.html(f'<div class="pm-card" style="border-left:4px solid {th.color(color_key)}">'
                f'<div style="color:{th.color(color_key)};font-weight:700;font-size:16px">{glyph} {a.status_label}</div>'
                f'<div style="margin:6px 0 10px;font-size:13px">{a.reason}</div>'
                f'<div style="font-size:12px;color:{th.color("ink.secondary")}">Khuyến nghị</div>'
                f'<div style="font-size:20px;font-weight:700">★ {ACTION_LABELS[a.recommended]}</div></div>')
        k = st.columns(3)
        k[0].html(ui.kpi_html("Xu hướng", f"{f.slope * 60:+.1f}".replace(".", ",").replace("-", "−"),
                              "°C/phút (bền với xung)"))
        k[1].html(ui.kpi_html("Nếu giữ nguyên", th.temp(f.t_proj), f"sau {th.duration(TWIN.advisor.decision_horizon_s)}"))
        k[2].html(ui.kpi_html("Sụt áp", f"{th.num(f.sag_mv)}", "mV so với trước sự cố"))
        st.markdown('<div class="pm-q">Nguyên nhân khả dĩ (chẩn đoán Bayes)</div>', unsafe_allow_html=True)
        st.html(_belief_html(a.belief))

    if a.options.empty:
        st.caption("Không có nguồn nhiệt dai dẳng nên không cần mô phỏng phương án. "
                   "Bạn vẫn có thể ra lệnh thủ công bên dưới — hệ thống sẽ chấm kết quả.")
    else:
        st.markdown('<div class="pm-q">So sánh phương án (mô phỏng Monte Carlo trên bản sao số)</div>',
                    unsafe_allow_html=True)
        st.html(_options_table(a))

    offered = list(a.options.action) if len(a.options) else ["wait", "boost_cooling", "reduce_load", "shift_load",
                                                              "reset", "stop", "maintenance"]
    bcols = st.columns(len(offered), gap="small")
    for col, action in zip(bcols, offered):
        col.button(ACTION_LABELS[action], key=f"twin_act_{action}", width="stretch", on_click=_command,
                   args=(focus, action),
                   type="primary" if action == a.recommended and a.status == adv.STATUS_DECIDE else "secondary",
                   help=f"Ra lệnh cho động cơ đang xem; kết quả được chấm sau {th.num(TWIN.advisor.eval_after_s)} s")
    if len(a.paths) > 2:
        others = [x for x in a.paths if x not in ("wait", a.recommended)]
        st.radio("Vẽ thêm dự báo của", [None, *others], horizontal=True, key="twin_compare",
                 format_func=lambda x: "—" if x is None else ACTION_LABELS[x])

    html, stats = _log_table(src, now)
    st.markdown('<div class="pm-q">Nhật ký quyết định và hậu quả</div>', unsafe_allow_html=True)
    if not html:
        st.caption("Chưa có lệnh nào trong ca này.")
        return
    n = sum(stats[v] for v in ("better", "same", "worse", "pending"))
    k = st.columns(4)
    k[0].html(ui.kpi_html("Lệnh đã ra", th.count(n), f"{th.count(stats['followed'])} theo khuyến nghị"))
    k[1].html(ui.kpi_html("Tốt lên", th.count(stats["better"]), "so với trước lệnh / giữ nguyên",
                          th.color("status.good") if stats["better"] else None))
    k[2].html(ui.kpi_html("Tệ đi", th.count(stats["worse"]), f"{th.count(stats['same'])} giữ nguyên",
                          th.color("status.critical") if stats["worse"] else None))
    k[3].html(ui.kpi_html("Dự báo trúng", th.pct(stats["hit"] / stats["judged"]) if stats["judged"] else "—",
                          "thực tế nằm trong dải P10–P90 ±1 °C"))
    st.html(html)


live()
with st.expander("Hệ thống ra khuyến nghị thế nào?", icon=":material/help:"):
    st.markdown(
        "- **Bản sao số**: mỗi động cơ là mô hình nhiệt hai nút — *thân* (hằng số thời gian τ ước lượng từ dữ liệu, "
        "56–400 s) và *điểm nóng* (τ ≈ 3 s). Tải danh định suy ngược từ phiên đo thật nên khi không có sự cố, "
        "mô phỏng tái tạo đúng nhiệt độ thật; điện áp và vị trí lấy từ dữ liệu thật.\n"
        "- **Thoáng qua vs hệ thống**: xung thoáng qua chỉ nạp nhiệt vào điểm nóng nên tắt trong vài giây; "
        "sự cố hệ thống (quá tải, mất làm mát, ma sát) nạp vào thân nên kéo dài. Hệ thống ước lượng xu hướng "
        "bằng Theil–Sen 45 s (bền trước xung) và dự kiến nhiệt sau 5 phút nếu giữ nguyên.\n"
        "- **Chẩn đoán**: quá tải làm sụt áp mạnh, ma sát sụt vừa, mất làm mát không sụt áp; phản ứng nhiệt "
        "sau mỗi lệnh cũng cập nhật niềm tin (ví dụ tăng làm mát mà không đỡ → nghiêng về mất làm mát).\n"
        "- **Phương án**: mỗi phương án được mô phỏng "
        f"{TWIN.advisor.n_samples} lần với nguyên nhân, trễ chấp hành và hiệu quả ngẫu nhiên. Tổn thất kỳ vọng = "
        f"{th.num(TWIN.advisor.exceed_cost)} × (½·P(vượt) + ½·tỷ lệ thời gian trên giới hạn + độ vượt trung bình / "
        f"{th.num(TWIN.advisor.excess_ref_c)} °C + ½·rủi ro ĐC cặp) + chi phí sản xuất.\n"
        "- **Hậu quả**: không có quyết định nào chắc chắn — tăng làm mát khi chính quạt hỏng gần như vô ích, "
        "chuyển tải có thể đẩy động cơ cặp vào báo động, khởi động lại gây xung dòng mà lỗi vẫn còn. "
        "Nguyên nhân thật chỉ được tiết lộ sau khi lệnh đã được chấm.")
cache.footer()
