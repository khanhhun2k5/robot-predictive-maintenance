"""Phát lại cảnh báo tăng nhiệt theo từng phiên và động cơ."""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from src.alerts.detector_config import DETECTOR
from src.ingestion.warehouse import DEFAULT_DB_PATH
from src.paths import PROJECT_ROOT

# Tham số đọc từ config/detector.toml; giữ tên hằng cho các module đang import.
HEAVY_SESSION = DETECTOR.heavy_session
THRESHOLDS = DETECTOR.thresholds
LOOKBACK_S = DETECTOR.lookback_s
SMOOTH_S = DETECTOR.smooth_s
HOLD_S = DETECTOR.hold_s
MAX_GAP_S = DETECTOR.max_gap_s
SCENARIOS = DETECTOR.scenarios


def temperature_rise(time, temperature, lookback_s=LOOKBACK_S):
    """Median lùi 1 s hiện tại trừ median đã biết ở mốc cách ít nhất lookback_s."""
    gaps = np.flatnonzero(np.diff(time) > MAX_GAP_S) + 1
    rise = np.full(len(time), np.nan)
    for segment in np.split(np.arange(len(time)), gaps):
        t = time[segment]
        values = temperature[segment]
        clean = np.where((values >= 0) & (values <= 100), values, np.nan)
        med = (pd.Series(clean, index=pd.to_timedelta(t, unit="s"))
               .rolling(f"{SMOOTH_S}s", min_periods=3).median().to_numpy())
        prior = np.searchsorted(t, t - lookback_s, side="right") - 1
        valid = (prior >= 0) & np.isfinite(clean)
        rise[segment[valid]] = med[valid] - med[prior[valid]]
    return rise


def alert_state(time, rise, threshold):
    """Bật sau HOLD_S trên ngưỡng, tắt khi mất điều kiện hoặc gián đoạn."""
    above = rise >= threshold
    new_run = above & np.r_[True, ~above[:-1] | (np.diff(time) > MAX_GAP_S)]
    first_above = np.maximum.accumulate(np.where(new_run, np.arange(len(time)), 0))
    return above & (time - time[first_above] >= HOLD_S)


def observed_durations(time):
    # Mỗi mẫu đại diện khoảng [t_i, t_{i+1}), trừ gián đoạn lớn.
    duration = np.r_[np.diff(time), 0.]
    duration[duration > MAX_GAP_S] = 0
    return duration


def alert_starts(active):
    return active & ~np.r_[False, active[:-1]]


def episode_bounds(label):
    """Chỉ số bắt đầu và chỉ số sau mẫu cuối của mỗi chuỗi nhãn 1 liên tiếp."""
    label = np.asarray(label)
    starts = np.flatnonzero((label == 1) & (np.r_[0, label[:-1]] != 1))
    stops = np.flatnonzero((label == 1) & (np.r_[label[1:], 0] != 1)) + 1
    return starts, stops


def evaluate(time, label, active):
    """Chấm theo mốc bật và theo thời gian giữ trạng thái."""
    duration = observed_durations(time)
    starts = alert_starts(active)
    episode_starts, episode_stops = episode_bounds(label)
    episodes = []
    for number, (start, stop) in enumerate(zip(episode_starts, episode_stops), 1):
        emitted = time[start:stop][starts[start:stop]]
        overlap = time[start:stop][active[start:stop]]
        first = emitted[0] if len(emitted) else np.nan
        observed = start != 0
        episodes.append(dict(
            episode=number, onset_observed=observed,
            first_label_1_s=time[start], last_label_1_s=time[stop - 1],
            first_alert_in_episode_s=first,
            first_active_in_episode_s=overlap[0] if len(overlap) else np.nan,
            active_at_onset=bool(active[start]),
            delay_s=first - time[start] if observed else np.nan,
            fault_s=duration[start:stop].sum(),
            active_fault_s=duration[start:stop][active[start:stop]].sum(),
        ))

    alarm_times = time[starts]
    false_alarm_times = time[starts & (label == 0)]
    delays = [e["delay_s"] for e in episodes if np.isfinite(e["delay_s"])]
    metrics = dict(
        motor_hours=duration.sum() / 3600,
        normal_motor_hours=duration[label == 0].sum() / 3600,
        fault_episodes=len(episodes),
        observed_onsets=int(np.count_nonzero(episode_starts > 0)),
        detected_observed=len(delays),
        episodes_with_active=sum(np.isfinite(e["first_active_in_episode_s"]) for e in episodes),
        alerts=len(alarm_times), false_alerts=len(false_alarm_times),
        first_alert_s=alarm_times[0] if len(alarm_times) else np.nan,
        alert_times_s=" | ".join(f"{t:.6f}" for t in alarm_times),
        false_alert_times_s=" | ".join(f"{t:.6f}" for t in false_alarm_times),
        fault_s=duration[label == 1].sum(),
        active_fault_s=duration[(label == 1) & active].sum(),
        active_normal_s=duration[(label == 0) & active].sum(),
    )
    return metrics, episodes


def read_samples(db_path, split="train"):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute("""
            SELECT session_id, motor_id, elapsed_s, temperature, label
            FROM samples
            WHERE split = ?
            ORDER BY session_id, motor_id, time_s, sample_index
        """, [split]).df()


def score_candidates(samples, lookback_s=LOOKBACK_S):
    for (session, motor), group in samples.groupby(["session_id", "motor_id"], sort=False):
        time = group.elapsed_s.to_numpy(dtype=float)
        if not np.isfinite(time).all() or (np.diff(time) < 0).any():
            raise ValueError(f"Thời gian không hợp lệ ở {session}, động cơ {motor}")
        if not group.label.isin([0, 1]).all():
            raise ValueError(f"Thiếu nhãn 0/1 ở {session}, động cơ {motor}")
        label = group.label.to_numpy()
        rise = temperature_rise(time, group.temperature.to_numpy(dtype=float), lookback_s)
        for threshold in THRESHOLDS:
            metrics, episodes = evaluate(time, label, alert_state(time, rise, threshold))
            key = dict(session_id=session, motor_id=motor, threshold=threshold)
            yield key | metrics, [key | episode for episode in episodes]


def curve(metrics):
    result = metrics.groupby("threshold", as_index=False).agg(
        tp=("detected_observed", "sum"), onsets=("observed_onsets", "sum"),
        false_alerts=("false_alerts", "sum"), motor_hours=("motor_hours", "sum"),
    )
    result["recall"] = ratio(result.tp, result.onsets)
    result["false_per_motor_hour"] = ratio(result.false_alerts, result.motor_hours)
    result["event_f1"] = ratio(2 * result.tp, result.onsets + result.tp + result.false_alerts)
    return result


def ratio(numerator, denominator):
    return numerator / np.where(np.asarray(denominator) > 0, denominator, np.nan)


def out_of_session(metrics, episodes):
    results, events, selections = [], [], []
    for held_out in metrics.session_id.unique():
        others = metrics[metrics.session_id != held_out]
        for scenario in SCENARIOS:
            train = others if scenario == "include_heavy" else others[others.session_id != HEAVY_SESSION]
            candidates = curve(train)
            if candidates.empty or candidates.onsets.max() == 0:
                raise ValueError(f"Cần phiên hiệu chỉnh có khởi phát lỗi cho {held_out}")
            best = candidates.sort_values(
                ["event_f1", "tp", "false_alerts", "threshold"],
                ascending=[False, False, True, False],
            ).iloc[0]
            chosen = dict(scenario=scenario, calibration_sessions=train.session_id.nunique(),
                          heavy_in_calibration=HEAVY_SESSION in set(train.session_id))
            selected = {"session_id": held_out} | chosen | {
                "threshold": best.threshold, "calibration_event_f1": best.event_f1,
            }
            selections.append(selected)
            results.append(metrics[(metrics.session_id == held_out)
                                   & (metrics.threshold == best.threshold)].assign(**chosen))
            events.append(episodes[(episodes.session_id == held_out)
                                   & (episodes.threshold == best.threshold)].assign(scenario=scenario))
    return pd.concat(results, ignore_index=True), pd.concat(events, ignore_index=True), pd.DataFrame(selections)


def summarize(results, events):
    summaries = []
    for scenario in SCENARIOS:
        for subset in ("all", "without_heavy", "heavy_only"):
            rows = results[results.scenario == scenario]
            fault = events[events.scenario == scenario]
            if subset != "all":
                include = subset == "heavy_only"
                rows = rows[(rows.session_id == HEAVY_SESSION) == include]
                fault = fault[(fault.session_id == HEAVY_SESSION) == include]
            durations = rows[["motor_hours", "normal_motor_hours", "fault_s",
                              "active_fault_s", "active_normal_s"]].sum()
            counts = rows[["fault_episodes", "observed_onsets", "detected_observed",
                           "episodes_with_active", "false_alerts"]].sum()
            delays = fault.delay_s.dropna()
            left = fault[~fault.onset_observed]
            summaries.append(dict(
                scenario=scenario, evaluation=subset, sessions=rows.session_id.nunique(),
                **counts.astype(int).to_dict(), **durations.to_dict(),
                false_per_motor_hour=ratio(counts.false_alerts, durations.motor_hours),
                false_per_normal_motor_hour=ratio(counts.false_alerts, durations.normal_motor_hours),
                onset_recall=ratio(counts.detected_observed, counts.observed_onsets),
                median_delay_s=delays.median(), p90_delay_s=delays.quantile(0.9),
                left_censored_episodes=len(left),
                left_censored_with_active=left.first_active_in_episode_s.notna().sum(),
                left_censored_state_recall=ratio(left.active_fault_s.sum(), left.fault_s.sum()),
                fault_state_recall=ratio(durations.active_fault_s, durations.fault_s),
            ))
    return pd.DataFrame(summaries)


def run(db_path, output_dir):
    scored = list(score_candidates(read_samples(db_path)))
    if not scored:
        raise ValueError("Kho không có mẫu train")
    metrics = pd.DataFrame(row for row, _ in scored)
    episodes = pd.DataFrame(event for _, group in scored for event in group)
    results, events, selections = out_of_session(metrics, episodes)
    results["false_per_motor_hour"] = ratio(results.false_alerts, results.motor_hours)
    results["false_per_normal_motor_hour"] = ratio(results.false_alerts, results.normal_motor_hours)
    results["fault_state_recall"] = ratio(results.active_fault_s, results.fault_s)
    delay = events.groupby(["scenario", "session_id", "motor_id"], as_index=False).agg(
        first_alert_in_fault_s=("first_alert_in_episode_s", "min"),
        median_delay_s=("delay_s", "median"),
    )
    results = results.merge(delay, how="left", on=["scenario", "session_id", "motor_id"])
    summary = summarize(results, events)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in {
        "by_session_motor": results, "episodes": events, "summary": summary,
        "selected_thresholds": selections,
        "threshold_tradeoffs": pd.concat([
            curve(metrics).assign(scope="all"),
            curve(metrics[metrics.session_id != HEAVY_SESSION]).assign(scope="without_heavy"),
        ], ignore_index=True),
    }.items():
        frame.to_csv(output_dir / f"{name}.csv", index=False, encoding="utf-8-sig", float_format="%.6f")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "reports" / "alert_replay")
    args = parser.parse_args()
    print(run(args.db, args.output).to_string(index=False))


if __name__ == "__main__":
    main()
