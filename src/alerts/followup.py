"""Đối chiếu cửa sổ 5 và 10 giây và ghi cảnh báo trên các phiên chưa có nhãn."""

import matplotlib
import numpy as np
import pandas as pd

from src.alerts.replay import (
    DEFAULT_DB_PATH, HEAVY_SESSION, PROJECT_ROOT, SCENARIOS, alert_starts, alert_state,
    out_of_session, read_samples, score_candidates, summarize, temperature_rise,
)

matplotlib.use("Agg")
from matplotlib import pyplot as plt

OUTPUT = PROJECT_ROOT / "reports" / "alert_followup"
WINDOWS = (5, 10)
BASE_THRESHOLD = 5
DEADLINE_S = 15


def diagnose(samples):
    traces = []
    for motor, group in samples[samples.session_id == HEAVY_SESSION].groupby("motor_id"):
        t = group.elapsed_s.to_numpy()
        x = group.temperature.to_numpy(dtype=float)
        y = group.label.to_numpy()
        rises = {w: temperature_rise(t, x, w) for w in WINDOWS}
        starts = np.flatnonzero((y == 1) & (np.r_[0, y[:-1]] == 0))
        stops = np.flatnonzero((y == 1) & (np.r_[y[1:], 0] == 0)) + 1
        for start, stop in zip(starts, stops):
            if start == 0:
                continue
            relative = t - t[start]
            around = (relative >= -15) & (relative <= DEADLINE_S)
            within = (np.arange(len(t)) >= start) & (np.arange(len(t)) < stop)
            scored = within & (relative <= DEADLINE_S)
            traces.append((
                motor, t[start], relative[around], x[around], within[around],
                {w: rises[w][around] for w in WINDOWS},
                {w: pd.Series(rises[w][scored]).max() for w in WINDOWS},
                int(np.count_nonzero(scored & ((x < 0) | (x > 100) | ~np.isfinite(x)))),
                int(np.count_nonzero(scored & ~np.isfinite(rises[5]))),
            ))
    rows = []
    fig, axes = plt.subplots(len(traces), 2, figsize=(11, 2.05 * len(traces)),
                             sharex=True, squeeze=False, layout="constrained")
    fig.suptitle(f"Mốc khởi phát quan sát được · Phiên {HEAVY_SESSION}")
    for axes_row, trace in zip(axes, traces):
        motor, onset, relative, x, within, rises, peaks, invalid, unavailable = trace
        rows.append(dict(session_id=HEAVY_SESSION, motor_id=motor, onset_s=onset,
                         peak_rise_5s=peaks[5], peak_rise_10s=peaks[10],
                         invalid_temperature_samples=invalid, unavailable_5s_score=unavailable))
        temp, rise = axes_row
        for ax in axes_row:
            ax.axvspan(0, relative[within][-1], color="#ffe4aa", alpha=.6)
            ax.axvline(0, color="#49566c", linewidth=.9, linestyle=":")
            ax.grid(axis="y", alpha=.2)
        temp.plot(relative, x, color="#344b64", linewidth=1)
        temp.set_ylabel(f"M{motor} · {onset:.2f} s")
        for window, color in zip(WINDOWS, ("#087886", "#be5429")):
            rise.plot(relative, rises[window], color=color, label=f"Cửa sổ {window} s")
        rise.axhline(BASE_THRESHOLD, color="#49566c", linestyle="--", label="Ngưỡng 5")
    axes[0, 0].set_title("Nhiệt độ gốc")
    axes[0, 1].set_title("Mức tăng nhiệt")
    axes[0, 1].legend(loc="lower left", fontsize=8, ncol=3)
    for ax in axes[-1]:
        ax.set_xlabel("Giây so với lúc nhãn chuyển 0 → 1")
    fig.savefig(OUTPUT / "onset_diagnostics.png", dpi=160)
    plt.close(fig)
    return pd.DataFrame(rows)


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
                         lookback_s=5, alerts=len(starts),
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
