"""Kiểm thử dựng báo cáo và giữ đúng các số liệu chính đã viết trong notebook/README."""

import shutil

import nbformat
import pandas as pd
import pytest
from IPython.core.inputtransformer2 import TransformerManager

from src.alerts.report import build
from src.paths import PROJECT_ROOT

REPORTS = PROJECT_ROOT / "reports"
NEEDED = [REPORTS / "alert_replay" / "threshold_tradeoffs.csv", REPORTS / "alert_replay" / "selected_thresholds.csv",
          *(REPORTS / "alert_followup" / f"{n}.csv" for n in
            ("window_comparison", "comparison_episodes", "unlabeled_replay", "onset_diagnostics"))]
have_reports = pytest.mark.skipif(not all(p.is_file() for p in NEEDED), reason="Chưa có CSV báo cáo cảnh báo")


@have_reports
def test_headline_numbers_match_saved_reports():
    """Các số trong phần 'Kết quả chính' của Alert_Replay.ipynb và README báo cáo."""
    w = pd.read_csv(REPORTS / "alert_followup" / "window_comparison.csv")
    row = w.set_index(["lookback_s", "scenario", "evaluation"])
    base = row.loc[(5, "include_heavy", "all")]
    assert (base.detected_within_15s, base.observed_onsets, base.false_alerts) == (7, 17, 3)
    assert round(base.false_per_motor_hour, 3) == 0.453 and round(base.motor_hours, 2) == 6.62
    assert row.loc[(5, "exclude_heavy", "all")].detected_within_15s == 5
    ten = row.loc[(10, "include_heavy", "all")]
    assert (ten.detected_within_15s, ten.false_alerts) == (6, 1)
    assert (w[w.evaluation.eq("heavy_only")].detected_within_15s == 0).all()

    t = pd.read_csv(REPORTS / "alert_followup" / "comparison_thresholds.csv")
    assert (t.loc[t.lookback_s.eq(10), "threshold"] == 8).all()
    u = pd.read_csv(REPORTS / "alert_followup" / "unlabeled_replay.csv")
    assert u.alerts.sum() == 8 and u.loc[u.alerts > 0, "session_id"].nunique() == 6 and len(u) == 48


@have_reports
def test_build_writes_png_pdf_and_tables(tmp_path):
    for folder in ("alert_replay", "alert_followup"):
        shutil.copytree(REPORTS / folder, tmp_path / "reports" / folder)
    report = build(tmp_path / "reports", tmp_path / "fig", tmp_path / "tab", db_path=None)

    assert set(report.figures) == {"alert_threshold_tradeoffs", "alert_window_comparison",
                                   "alert_detection_delays", "alert_unlabeled_timeline"}
    for name in report.figures:
        assert {p.suffix for p in report.files[name]} == {".png", ".pdf"}
        assert all(p.is_file() and p.parent == tmp_path / "fig" for p in report.files[name])
    key = pd.read_csv(tmp_path / "tab" / "alert_key_results.csv", encoding="utf-8-sig")
    assert len(key) == 12 and "7/17" in key["Phát hiện trong 15 s"].tolist()
    assert (tmp_path / "tab" / "alert_key_results.md").read_text(encoding="utf-8").startswith("**Kết quả")


def test_notebook_code_cells_compile_and_rebuild_before_evaluation():
    nb = nbformat.read(PROJECT_ROOT / "Alert_Replay.ipynb", as_version=4)
    transform = TransformerManager().transform_cell
    for number, cell in enumerate(nb.cells):
        if cell.cell_type == "code":
            compile(transform(cell.source), f"cell {number}", "exec")
    setup = next(c.source for c in nb.cells if c.cell_type == "code")
    assert "matplotlib.use" not in setup
    assert setup.index("followup.main()") < setup.index("evaluation.run(")
    assert not any(o.get("output_type") == "error" for c in nb.cells for o in c.get("outputs", []))
