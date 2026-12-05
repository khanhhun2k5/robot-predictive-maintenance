"""Kiểm thử chẩn đoán khởi phát và nhật ký phát lại trên phiên chưa có nhãn."""

import numpy as np
import pandas as pd
import pytest

from src.alerts.followup import (
    BASE_THRESHOLD, diagnose, diagnostics_table, log_unlabeled, onset_traces,
)
from src.alerts.replay import HEAVY_SESSION, episode_bounds


def _session(session_id=HEAVY_SESSION):
    time = np.arange(0, 60, 0.25)
    temperature = np.where(time < 20, 30.0, 33.0)
    temperature[time == 22] = 255  # mẫu ngoài dải 0–100 trong đoạn được chấm
    m1 = pd.DataFrame(dict(session_id=session_id, motor_id=1, elapsed_s=time, temperature=temperature,
                           label=((time >= 20) & (time < 30)).astype(int)))
    # M2 lỗi ngay từ đầu chuỗi → không có mốc khởi phát quan sát được.
    m2 = m1.assign(motor_id=2, label=(time < 10).astype(int))
    return pd.concat([m1, m2], ignore_index=True)


@pytest.mark.parametrize("label, starts, stops", [
    ([], [], []),
    ([0, 0], [], []),
    ([1, 1, 0, 1], [0, 3], [2, 4]),
    ([0, 1, 1, 1, 0, 0, 1, 0], [1, 6], [4, 7]),
])
def test_episode_bounds(label, starts, stops):
    got = episode_bounds(np.array(label))
    assert got[0].tolist() == starts and got[1].tolist() == stops


def test_onset_traces_skip_left_censored_and_report_peaks():
    traces = onset_traces(_session())
    assert [t["motor_id"] for t in traces] == [1]
    trace = traces[0]
    assert trace["onset_s"] == 20
    assert trace["relative_s"].min() == -15 and trace["relative_s"].max() == 15
    assert trace["within"].sum() == 40  # 10 s nhãn 1 ở bước 0,25 s
    assert trace["peaks"][5] == 3 and trace["peaks"][10] == 3
    assert trace["invalid"] == 1

    table = diagnostics_table(traces)
    assert table.columns.tolist()[:3] == ["session_id", "motor_id", "onset_s"]
    assert table.peak_rise_5s.tolist() == [3]
    assert diagnostics_table([]).empty


def test_onset_traces_only_use_requested_session():
    assert onset_traces(_session("khác")) == []


def test_diagnose_saves_png_and_pdf(tmp_path):
    table = diagnose(_session(), output=tmp_path)
    assert len(table) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["onset_diagnostics.pdf", "onset_diagnostics.png"]


def test_log_unlabeled_records_every_pair_with_alert_times():
    time = np.arange(0, 30, 0.25)
    rising = pd.DataFrame(dict(session_id="test-a", motor_id=1, elapsed_s=time,
                               temperature=np.where(time < 10, 30.0, 30.0 + BASE_THRESHOLD), label=np.nan))
    flat = rising.assign(motor_id=2, temperature=30.0)
    log = log_unlabeled(pd.concat([rising, flat]))

    assert log[["session_id", "motor_id", "alerts"]].values.tolist() == [["test-a", 1, 1], ["test-a", 2, 0]]
    assert log.alert_times_s.tolist() == ["11.000000", ""]
    assert (log.threshold == BASE_THRESHOLD).all() and (log.lookback_s == 5).all()
