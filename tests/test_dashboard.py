"""Kiểm thử dashboard: định dạng số VN, thành phần HTML, tầng dữ liệu, biểu đồ và 8 trang."""

import io
import zipfile

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from src.dashboard import charts, data, export
from src.dashboard import components as ui
from src.dashboard import theme as th
from src.ingestion.warehouse import DEFAULT_DB_PATH, MotorWarehouse
from src.live import engine
from src.live.engine import MotorSnapshot


# --------------------------------------------------------------------------- #
# Định dạng số (số phải rõ, đúng kiểu Việt Nam)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("value, expected", [
    (0.41, "41 %"), (0.0066, "0,7 %"), (0, "0 %"), (1, "100 %"),
    (0.9968, "99,7 %"),        # không được làm tròn thành 100 % khi vẫn còn mẫu lỗi
    (0.99996, "99,99 %"), (np.nan, "—"), (None, "—"),
])
def test_pct(value, expected) -> None:
    assert th.pct(value) == expected


def test_num_count_and_units() -> None:
    assert th.num(1234.5, 1) == "1.234,5"
    assert th.count(320796) == "320.796"
    assert th.num(float("inf")) == "—"
    assert "°C" in th.temp(41.2)
    assert th.eta(np.inf, 120) == th.eta(500, 120)      # ngoài tầm hiển thị → cùng ký hiệu


def test_chart_vn_formatter() -> None:
    assert charts._vn("{:.1%}", 0.012) == "1,2%"
    assert charts._vn("{:,.0f}", 1752) == "1.752"
    assert charts._vn("{:+.0f}", -16) == "−16"
    assert charts._vn(th.pct, 0.5) == "50 %"


def test_level_meta_has_icon_text_and_color_for_every_level() -> None:
    for level in range(5):
        meta = th.level_meta(level)
        assert meta["label"] and meta["color"].startswith("#")
        assert ui.LEVEL_GLYPH[level]


# --------------------------------------------------------------------------- #
# Thành phần HTML
# --------------------------------------------------------------------------- #
def _snap(level: int, **kw) -> MotorSnapshot:
    base = dict(motor_id=3, level=level, temperature=45.0, rise=3.1, eta_s=40.0, limit=47.0, age_s=0.2,
                last_t=10.0, raw_level=level)
    return MotorSnapshot(**{**base, **kw})


def test_tile_html_redundant_coding_and_new_badge() -> None:
    html = ui.tile_html(_snap(engine.ALERT), [40, 42, 45], 120, is_new=True)
    meta = th.level_meta(engine.ALERT)
    assert meta["label"] in html and meta["color"] in html and ui.LEVEL_GLYPH[engine.ALERT] in html
    assert "MỚI" in html and "data:image/svg+xml;base64," in html and "<svg" not in html
    assert "MỚI" not in ui.tile_html(_snap(engine.NORMAL), [40, 41], 120)
    cooling = ui.tile_html(_snap(engine.ALERT, raw_level=engine.NORMAL), [40], 120)
    assert "đang hạ mức" in cooling
    offline = ui.tile_html(_snap(engine.OFFLINE, temperature=np.nan, age_s=7.0), [], 120)
    assert "—" in offline and "không có mẫu" in offline


def test_banner_counts_motors_needing_attention() -> None:
    snaps = [_snap(engine.NORMAL, motor_id=1), _snap(engine.WATCH, motor_id=2), _snap(engine.CRITICAL, motor_id=5)]
    html = ui.banner_html(snaps, "01:02:03", "Phiên x")
    assert '<span class="hero">2</span>' in html
    assert "động cơ 5" in html and th.level_meta(engine.CRITICAL)["label"] in html
    calm = ui.banner_html([_snap(engine.NORMAL, motor_id=m) for m in range(1, 7)], "00:00:00", "")
    assert "Mọi động cơ bình thường" in calm and '<span class="hero">0</span>' in calm


def test_html_escapes_text() -> None:
    assert "<script>" not in ui.kpi_html("<script>", "1", "x")
    assert "<b>" not in ui.feed_row_html(1, 2, "<b>x</b>", "1s", acked=False)
    table = ui.table_html(["<i>h</i>"], [["ô"]])
    assert "&lt;i&gt;" in table


def test_bar_cell_clamps_share() -> None:
    assert "width:100%" in ui.bar_cell_html(5, 2, "5", "#000")
    assert "width:0%" in ui.bar_cell_html(np.nan, 2, "—", "#000")
    assert "width:0%" in ui.bar_cell_html(1, 0, "1", "#000")


# --------------------------------------------------------------------------- #
# Tầng dữ liệu + biểu đồ trên kho tổng hợp
# --------------------------------------------------------------------------- #
def test_data_functions_return_frames(alert_warehouse: MotorWarehouse) -> None:
    wh = alert_warehouse
    plain = ["playlist_samples", "session_info", "normal_band", "detector_kpi", "session_motor", "alert_history",
             "daily_motor", "session_frames", "hourly_motor", "mode_temperature", "forecast_quality", "correlation",
             "quality_kpis", "quality_pareto", "quality_heatmap", "missing_pairs", "table_counts"]
    for name in plain:
        out = getattr(data, name)(wh)
        assert isinstance(out, (pd.DataFrame, pd.Series, dict)), name
    assert len(data.episodes(wh, 5.0)) == 2
    assert set(data.episodes(wh, 5.0).outcome) <= {"Kịp", "Trễ", "Bỏ sót", "Không rõ khởi phát"}
    assert len(data.detector_by_motor(wh, 5.0)) >= 1
    assert len(data.pair_trace(wh, "20240301_090000", 1))
    assert isinstance(data.raw_file_count(wh), int)


def test_charts_build_from_warehouse(alert_warehouse: MotorWarehouse) -> None:
    wh = alert_warehouse
    kpi = data.detector_kpi(wh)
    eps = data.episodes(wh, 5.0)
    by_motor = data.detector_by_motor(wh, 5.0)
    daily = data.daily_motor(wh)
    figs = [
        charts.tradeoff_chart(kpi, 5.0),
        charts.dumbbell_chart(eps, 15),
        charts.motor_meter_chart(by_motor, "recall_deadline", "x", th.pct, "#0aac23"),
        charts.animated_session_chart(data.session_frames(wh)),
        charts.daily_heatmap(daily, "headroom", "x", "{:+.0f}", [[0, "#000"], [1, "#fff"]], zmid=0),
        charts.daily_trend_chart(daily, 1),
        charts.mode_box_chart(data.mode_temperature(wh)),
        charts.forecast_quality_chart(data.forecast_quality(wh)),
        charts.pareto_chart(["a", "b"], np.array([3, 1]), "x", "#e76624"),
        charts.correlation_heatmap(data.correlation(wh)),
    ]
    assert all(isinstance(f, go.Figure) for f in figs)
    # Biểu đồ động có một khung cho mỗi phiên.
    assert len(figs[3].frames) == data.session_frames(wh).session_id.nunique()
    # Nhãn ngưỡng chỉ ở hai đầu và điểm đang chọn (không đè chữ).
    labels = [t for t in figs[0].data[0].text if t]
    assert len(labels) <= 3


def test_live_charts_from_engine_trace() -> None:
    t = np.arange(0, 120, 0.1)
    y = 33 + 1.5 * np.clip(t - 40, 0, 15)
    tr = engine.analyze_motor(t, y, 1).assign(motor_id=1, voltage=7200.0, position=500.0,
                                          label=(t >= 40).astype(float))
    band = pd.Series({"p05": 30.0, "p50": 40.0, "p95": 50.0})
    fig = charts.rise_chart(tr, 100.0, 5.0, 2.5, 120)
    assert isinstance(fig, go.Figure)
    runs = charts.level_runs(tr.t.to_numpy(), tr.level.to_numpy())
    assert len(runs) >= 1 and (runs.stop >= runs.start).all()
    assert isinstance(charts.event_chart(tr, 40, 60, 66, 1), go.Figure)
    forecast = engine.forecast_path(engine.motor_states(t, y))
    assert isinstance(charts.motor_temperature_chart(tr, band, 66, 100.0, forecast, 1, 120), go.Figure)
    assert isinstance(charts.motor_temperature_chart(tr, band, 66, 100.0, None, 1, 120), go.Figure)


def test_export_zip_contains_png_and_pdf(alert_warehouse: MotorWarehouse) -> None:
    kpi = data.detector_kpi(alert_warehouse)
    blob = export.figures_zip({"danh_doi": lambda: export.tradeoff_figure(kpi, 5.0)})
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert {"danh_doi.png", "danh_doi.pdf"} <= set(names)


# --------------------------------------------------------------------------- #
# 8 trang chạy được trên kho thật (bỏ qua nếu chưa build kho)
# --------------------------------------------------------------------------- #
PAGES = ["views/1_Trung_tam_canh_bao.py", "views/2_Chi_tiet_dong_co.py", "views/3_Nhat_ky_su_co.py",
         "views/4_Hieu_qua_canh_bao.py", "views/5_Xu_the_du_bao.py", "views/6_Suc_khoe_dong_co.py",
         "views/7_Chat_luong_du_lieu.py", "views/8_Kho_pipeline.py"]


@pytest.mark.skipif(not DEFAULT_DB_PATH.exists(), reason="chưa build kho thật (data/processed)")
@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_exception(page: str) -> None:
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app), default_timeout=180)
    at.run()
    at.switch_page(page).run()
    assert not at.exception, [e.value for e in at.exception]


TWIN_PAGES = ["views/9_Dieu_hanh_su_co.py", "views/1_Trung_tam_canh_bao.py", "views/2_Chi_tiet_dong_co.py",
              "views/3_Nhat_ky_su_co.py"]


@pytest.mark.skipif(not DEFAULT_DB_PATH.exists(), reason="chưa build kho thật (data/processed)")
@pytest.mark.parametrize("page", TWIN_PAGES)
def test_pages_render_on_twin_source(page: str) -> None:
    """Nguồn mô phỏng dùng chung giao diện LiveSource: trang điều hành và 3 trang trực tiếp đều chạy."""
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app), default_timeout=180)
    at.session_state["source_kind"] = "twin"
    at.run()
    twin = at.session_state["twin"]
    twin.pause()
    twin.paused_at = 420.0                 # đủ lịch sử cho bộ tư vấn
    at.switch_page(page).run()
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.skipif(not DEFAULT_DB_PATH.exists(), reason="chưa build kho thật (data/processed)")
def test_twin_page_records_an_operator_command() -> None:
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app), default_timeout=180)
    at.session_state["source_kind"] = "twin"
    at.run()
    twin = at.session_state["twin"]
    twin.pause()
    twin.paused_at = 420.0
    at.switch_page("views/9_Dieu_hanh_su_co.py").run()
    at.button(key="twin_act_reduce_load").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert [r.action for r in twin.plant.actions] == ["reduce_load"]
    assert "Nhật ký quyết định" in "".join(m.value for m in at.markdown)


def test_batched_reference_shapes_match_plotly() -> None:
    """Đường/vùng tham chiếu gom lô phải sinh đúng shape + chú thích như add_hline/add_vrect của Plotly."""
    import json

    import plotly.graph_objects as go

    from src.dashboard import charts

    calls = [("hline", dict(y=51, line=dict(color="#f00", width=1.5, dash="dash"), annotation_text="Giới hạn",
                            annotation_position="top left", annotation_font=dict(size=11))),
             ("vline", dict(x=-12.5, line=dict(color="#888", width=1), annotation_text="Bật")),
             ("vrect", dict(x0=1, x1=4, fillcolor="rgba(1,2,3,0.2)", line_width=0, layer="below")),
             ("hrect", dict(y0=0, y1=12, fillcolor="#123456", line_width=0, layer="below"))]
    ref, new = go.Figure(), go.Figure()
    for kind, kw in calls:
        getattr(ref, f"add_{kind}")(**kw)
        getattr(charts, f"_{kind}")(new, **kw)
    charts._annotate(new, x=0, y=1, text="a", showarrow=False)
    ref.add_annotation(x=0, y=1, text="a", showarrow=False)
    charts._flush(new)

    def norm(fig, key):
        return sorted(json.dumps(d, sort_keys=True) for d in fig.to_plotly_json()["layout"].get(key, []))

    assert norm(new, "shapes") == norm(ref, "shapes")
    assert norm(new, "annotations") == norm(ref, "annotations")
    assert charts._flush(new) is new and len(new.layout.shapes) == 4        # gọi lại không nhân đôi
