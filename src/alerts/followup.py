"""Đối chiếu cửa sổ 5 và 10 giây và ghi cảnh báo trên các phiên chưa có nhãn."""

import numpy as np
import pandas as pd

from src.alerts.detector_config import DETECTOR
from src.alerts.plots import plot_onset_diagnostics
from src.alerts.replay import (
    DEFAULT_DB_PATH, HEAVY_SESSION, LOOKBACK_S, PROJECT_ROOT, SCENARIOS, alert_starts, alert_state,
    episode_bounds, out_of_session, read_samples, score_candidates, summarize, temperature_rise,
)
from src.reporting import publication_style, save_figure

OUTPUT = PROJECT_ROOT / "reports" / "alert_followup"
WINDOWS = DETECTOR.windows
BASE_THRESHOLD = DETECTOR.base_threshold
DEADLINE_S = DETECTOR.deadline_s
CONTEXT_S = 15


def onset_traces(samples, session_id=HEAVY_SESSION):
    """Chuỗi quanh mỗi mốc 0 → 1 quan sát được (bỏ đợt bắt đầu ngay đầu chuỗi)."""
    traces = []
    for motor, group in samples[samples.session_id == session_id].groupby("motor_id"):
        t = group.elapsed_s.to_numpy(dtype=float)
        x = group.temperature.to_numpy(dtype=float)
        rises = {w: temperature_rise(t, x, w) for w in WINDOWS}
        index = np.arange(len(t))
        for start, stop in zip(*episode_bounds(group.label.to_numpy())):
            if start == 0:
                continue
            relative = t - t[start]
            around = (relative >= -CONTEXT_S) & (relative <= DEADLINE_S)
            within = (index >= start) & (index < stop)
            scored = within & (relative <= DEADLINE_S)
            traces.append(dict(
                session_id=session_id, motor_id=int(motor), onset_s=float(t[start]),
                relative_s=relative[around], temperature=x[around], within=within[around],
                rises={w: rises[w][around] for w in WINDOWS},
                peaks={w: pd.Series(rises[w][scored]).max() for w in WINDOWS},
                invalid=int(np.count_nonzero(scored & ((x < 0) | (x > 100) | ~np.isfinite(x)))),
                unavailable=int(np.count_nonzero(scored & ~np.isfinite(rises[5]))),
            ))
    return traces


def diagnostics_table(traces):
    columns = ["session_id", "motor_id", "onset_s", "peak_rise_5s", "peak_rise_10s",
               "invalid_temperature_samples", "unavailable_5s_score"]
    return pd.DataFrame([dict(
        session_id=tr["session_id"], motor_id=tr["motor_id"], onset_s=tr["onset_s"],
        peak_rise_5s=tr["peaks"][5], peak_rise_10s=tr["peaks"][10],
        invalid_temperature_samples=tr["invalid"], unavailable_5s_score=tr["unavailable"],
    ) for tr in traces], columns=columns)


def diagnose(samples, output=OUTPUT):
    """Lưu hình quanh mốc khởi phát (PNG + PDF) và trả về bảng chẩn đoán."""
    traces = onset_traces(samples)
    with publication_style():
        fig = plot_onset_diagnostics(traces, BASE_THRESHOLD, HEAVY_SESSION)
        save_figure(fig, "onset_diagnostics", directory=output)
    return diagnostics_table(traces)


def compare(samples):
    summaries, episode_rows, threshold_rows = [], [], []
    for window in WINDOWS:
        scored = list(score_candidates(samples, lookback_s=window))
        metrics = pd.DataFrame(row for row, _ in scored)
        episodes = pd.DataFrame(event for _, group in scored for event in group)
        results, events, selections = out_of_session(metrics, episodes)
        events["detected_within_15s"] = events.delay_s.between(0, DEADLINE_S)
        summary = summarize(results, events)
        for scenario in SCENARIOS:
            fault = events[events.scenario == scenario]
            counts = {
                "all": fault.detected_within_15s.sum(),
                "without_heavy": fault.loc[fault.session_id != HEAVY_SESSION, "detected_within_15s"].sum(),
                "heavy_only": fault.loc[fault.session_id == HEAVY_SESSION, "detected_within_15s"].sum(),
            }
            selected = summary.scenario == scenario
            summary.loc[selected, "detected_within_15s"] = summary.loc[selected, "evaluation"].map(counts)
        summary["detected_within_15s"] = summary.detected_within_15s.astype(int)
        summaries.append(summary.assign(lookback_s=window))
        episode_rows.append(events.assign(lookback_s=window))
        threshold_rows.append(selections.assign(lookback_s=window))
    return tuple(pd.concat(frames, ignore_index=True)
                 for frames in (summaries, episode_rows, threshold_rows))


def log_unlabeled(samples):
    rows = []
    for (session, motor), group in samples.groupby(["session_id", "motor_id"]):
        time = group.elapsed_s.to_numpy()
        rise = temperature_rise(time, group.temperature.to_numpy(dtype=float))
        active = alert_state(time, rise, BASE_THRESHOLD)
        starts = time[alert_starts(active)]
        rows.append(dict(session_id=session, motor_id=motor, threshold=BASE_THRESHOLD,
                         lookback_s=LOOKBACK_S, alerts=len(starts),
                         alert_times_s=" | ".join(f"{t:.6f}" for t in starts)))
    return pd.DataFrame(rows)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    samples = read_samples(DEFAULT_DB_PATH)
    summary, episodes, thresholds = compare(samples)
    for name, frame in {
        "onset_diagnostics": diagnose(samples),
        "window_comparison": summary,
        "comparison_episodes": episodes,
        "comparison_thresholds": thresholds,
        "unlabeled_replay": log_unlabeled(read_samples(DEFAULT_DB_PATH, split="test")),
    }.items():
        frame.to_csv(OUTPUT / f"{name}.csv", index=False, encoding="utf-8-sig", float_format="%.6f")


if __name__ == "__main__":
    main()
