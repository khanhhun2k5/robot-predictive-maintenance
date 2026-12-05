"""Kiểm thử khói: mỗi trang Streamlit chạy hết không ném lỗi (cần kho và báo cáo thật)."""

import pytest
from streamlit.testing.v1 import AppTest

from src.dashboard.data import REPORT_FILES, REPORTS_DIR, headline_kpis, load_report
from src.ingestion.warehouse import DEFAULT_DB_PATH
from src.paths import PROJECT_ROOT

READY = DEFAULT_DB_PATH.exists() and all((REPORTS_DIR / f).exists() for f in REPORT_FILES.values())
pytestmark = pytest.mark.skipif(not READY, reason="Cần data/processed/motors.duckdb và reports/")

PAGES = ["app.py", "pages/0_Tong_quan.py", "pages/1_Giam_sat_phien.py", "pages/2_Danh_gia_canh_bao.py",
         "pages/3_Chat_luong_du_lieu.py", "pages/4_Phien_test.py"]


@pytest.mark.parametrize("page", PAGES)
def test_page_runs(page: str) -> None:
    at = AppTest.from_file(str(PROJECT_ROOT / page), default_timeout=120).run()
    assert not at.exception, at.exception
    assert at.title  # trang có tiêu đề


def test_overview_kpis_follow_lookback() -> None:
    at = AppTest.from_file(str(PROJECT_ROOT / "pages/0_Tong_quan.py"), default_timeout=120).run()
    detected = at.metric[1].value
    assert detected == "7/17"  # cấu hình gốc: 5 s, có phiên lớn
    at.session_state["lookback"] = 10
    at.run()
    assert not at.exception
    kpi = headline_kpis(load_report("window_comparison"), "include_heavy", 10)
    assert at.metric[1].value == f"{kpi.detected_within_deadline}/{kpi.observed_onsets}"


def _texts(at: AppTest) -> str:
    parts = [m.label + str(m.value) for m in at.metric] + [e.value for e in at.caption]
    parts += [df.value.to_string() for df in at.dataframe]
    return " ".join(parts)


def test_unlabeled_pages_show_no_accuracy() -> None:
    """Phiên test chưa có nhãn: không được hiện recall, cảnh báo giả hay kết luận đúng/giả."""
    at = AppTest.from_file(str(PROJECT_ROOT / "pages/4_Phien_test.py"), default_timeout=120).run()
    assert not at.exception
    text = _texts(at).lower()
    for word in ("recall", "cảnh báo giả", "đúng", "giả /"):
        assert word not in text
    at = AppTest.from_file(str(PROJECT_ROOT / "pages/1_Giam_sat_phien.py"), default_timeout=120)
    at.session_state["split"] = "test"
    at.run()
    at.sidebar.slider[0].set_value(0.5).run()
    assert not at.exception
    verdicts = set(at.dataframe[0].value["verdict"]) if at.dataframe else set()
    assert verdicts <= {"Chưa có nhãn"}


def test_session_page_no_motor_selected() -> None:
    at = AppTest.from_file(str(PROJECT_ROOT / "pages/1_Giam_sat_phien.py"), default_timeout=120).run()
    at.sidebar.multiselect[0].set_value([]).run()
    assert not at.exception
    assert any("Chọn ít nhất một động cơ" in i.value for i in at.info)


def test_session_page_threshold_changes_log() -> None:
    at = AppTest.from_file(str(PROJECT_ROOT / "pages/1_Giam_sat_phien.py"), default_timeout=120)
    at.session_state["split"] = "train"
    at.session_state["session_id"] = "20240325_155003"  # phiên lớn, có nhiều đoạn lỗi
    at.run()
    assert not at.exception
    at.sidebar.slider[0].set_value(0.5).run()
    assert not at.exception
    assert len(at.dataframe) >= 1  # ngưỡng thấp → có cảnh báo
