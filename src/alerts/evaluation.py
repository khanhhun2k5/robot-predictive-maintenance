"""Đánh giá cấu hình cố định trên các phiên ngoài tập hiệu chỉnh."""

import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from src.alerts.followup import BASE_THRESHOLD, DEADLINE_S, OUTPUT as FOLLOWUP
from src.alerts.replay import (
    DEFAULT_DB_PATH, HOLD_S, LOOKBACK_S, PROJECT_ROOT, alert_starts, alert_state,
    evaluate, observed_durations, ratio, temperature_rise,
)

OUTPUT = PROJECT_ROOT / "reports" / "alert_evaluation"
PAIR = ["session_id", "motor_id"]
SAMPLE = [*PAIR, "sample_index"]
EPISODE_COLUMNS = [
    *PAIR, "episode", "onset_observed", "first_label_1_s", "last_label_1_s",
    "first_alert_in_episode_s", "first_active_in_episode_s", "active_at_onset",
    "delay_s", "fault_s", "active_fault_s", "fault_state_recall", "detected_within_15s",
]
SCORED_COLUMNS = [
    "fault_episodes", "observed_onsets", "detected_within_15s", "false_alerts",
    "normal_motor_hours", "fault_state_recall", "false_per_motor_hour", "median_delay_s",
    "left_censored_episodes", "left_censored_state_recall",
]


def load_samples(db_path, labels_path=None):
    with duckdb.connect(str(db_path), read_only=True) as con:
        samples = con.sql("""
            SELECT split, session_id, motor_id, sample_index, elapsed_s, temperature, label
            FROM samples WHERE split <> 'train'
            ORDER BY session_id, motor_id, time_s, sample_index
        """).df()
        train_sessions = set(con.sql("SELECT DISTINCT session_id FROM samples WHERE split = 'train'").df().session_id)
    if samples.empty or samples[SAMPLE].isna().any().any() or samples.duplicated(SAMPLE).any():
        raise ValueError("Cần mẫu đánh giá có khóa phiên–động cơ–mẫu đầy đủ và duy nhất")
    if train_sessions.intersection(samples.session_id):
        raise ValueError("Phiên đánh giá trùng tập train")
    if not samples.label.dropna().isin([0, 1]).all():
        raise ValueError("Nhãn trong DuckDB phải là 0 hoặc 1")
    samples["label_source"] = np.where(samples.label.notna(), "DuckDB samples.label", "")
    if labels_path is None:
        return samples

    labels = pd.read_csv(labels_path, dtype={"session_id": str})[[*SAMPLE, "elapsed_s", "label"]]
    if labels[SAMPLE].isna().any().any() or not labels.label.isin([0, 1]).all():
        raise ValueError("Tệp nhãn cần khóa đầy đủ và nhãn 0/1")
    joined = samples.merge(labels, on=SAMPLE, how="outer", validate="one_to_one",
                           suffixes=("", "_confirmed"), indicator=True)
    matched = joined["_merge"].eq("both")
    if joined["_merge"].eq("right_only").any() or not np.allclose(
        joined.loc[matched, "elapsed_s"], joined.loc[matched, "elapsed_s_confirmed"],
        rtol=0, atol=0.0000005,
    ):
        raise ValueError("Tệp nhãn có khóa hoặc mốc thời gian không khớp DuckDB")
    existing = matched & joined.label.notna()
    if not joined.loc[existing, "label"].eq(joined.loc[existing, "label_confirmed"]).all():
        raise ValueError("Tệp nhãn mâu thuẫn với nhãn trong DuckDB")
    joined.loc[matched, "label"] = joined.loc[matched, "label_confirmed"]
    joined.loc[matched, "label_source"] = f"CSV: {Path(labels_path).name}"
    return joined[samples.columns].sort_values(SAMPLE)


def score(samples):
    pairs, episodes, alerts = [], [], []
    for (session, motor), group in samples.groupby(PAIR, sort=False):
        key = dict(session_id=session, motor_id=motor)
        time = group.elapsed_s.to_numpy(dtype=float)
        if (not np.isfinite(time).all() or time[0] < 0 or (np.diff(time) <= 0).any()
                or not np.array_equal(group.sample_index, np.arange(len(group)))):
            raise ValueError(f"Thứ tự mẫu hoặc thời gian không hợp lệ ở {session}, M{motor}")
        label = group.label.to_numpy()
        labeled = group.label.notna().sum()
        scored = labeled == len(group)
        rise = temperature_rise(time, group.temperature.to_numpy(dtype=float), LOOKBACK_S)
        active = alert_state(time, rise, BASE_THRESHOLD)
        starts = np.flatnonzero(alert_starts(active))
        alert_times = [f"{time[i]:.6f}" for i in starts]
        row = dict(**key, split=group.split.iloc[0], samples=len(group), labeled_samples=labeled,
                   label_source=" | ".join(sorted(set(group.label_source) - {""})),
                   scored=scored, motor_hours=observed_durations(time).sum() / 3600,
                   alerts=len(starts), alert_times_s=" | ".join(alert_times))
        row.update(dict.fromkeys(SCORED_COLUMNS, np.nan))
        if scored:
            metrics, events = evaluate(time, label, active)
            event_frame = pd.DataFrame(events, columns=EPISODE_COLUMNS[2:-2])
            event_frame["fault_state_recall"] = ratio(event_frame.active_fault_s, event_frame.fault_s)
            event_frame["detected_within_15s"] = (
                event_frame.delay_s.between(0, DEADLINE_S).astype("boolean")
                .where(event_frame.onset_observed.astype(bool))
            )
            episodes.extend(event_frame.assign(**key).to_dict("records"))
            row.update({column: metrics[column] for column in SCORED_COLUMNS if column in metrics})
            row.update(detected_within_15s=int(event_frame.detected_within_15s.sum()),
                       false_per_motor_hour=ratio(metrics["false_alerts"], metrics["motor_hours"]),
                       median_delay_s=event_frame.delay_s.dropna().astype(float).median(),
                       fault_state_recall=ratio(metrics["active_fault_s"], metrics["fault_s"]),
                       **left_censored_metrics(event_frame))
        pairs.append(row)
        alerts.extend(dict(**key, replay_alert_number=number, replay_alert_s=when,
                           label_at_replay=label[index]) for number, (index, when)
                      in enumerate(zip(starts, alert_times), 1))
    return (pd.DataFrame(pairs), pd.DataFrame(episodes, columns=EPISODE_COLUMNS),
            pd.DataFrame(alerts, columns=[*PAIR, "replay_alert_number", "replay_alert_s", "label_at_replay"]))


def left_censored_metrics(events):
    left = events[~events.onset_observed.astype(bool)]
    return dict(left_censored_episodes=len(left),
                left_censored_state_recall=ratio(left.active_fault_s.sum(), left.fault_s.sum()))


def compare_alerts(alerts, reference):
    old_alerts = [
        dict(session_id=row.session_id, motor_id=row.motor_id,
             reference_alert_number=number, reference_alert_s=when)
        for row in reference.itertuples() for number, when
        in enumerate(row.alert_times_s.split(" | ") if row.alert_times_s else [], 1)
    ]
    old = pd.DataFrame(old_alerts, columns=[*PAIR, "reference_alert_number", "reference_alert_s"])
    result = old.merge(alerts, left_on=[*PAIR, "reference_alert_s"], right_on=[*PAIR, "replay_alert_s"],
                       how="outer", validate="one_to_one", indicator=True)
    result["comparison"] = result.pop("_merge").map({
        "left_only": "reference_only", "right_only": "replay_only", "both": "match",
    }).astype(str)
    chronological = result.replay_alert_s.fillna(result.reference_alert_s).astype(float)
    return result.assign(sort_s=chronological).sort_values([*PAIR, "sort_s"]).drop(columns="sort_s")


def summarize_evaluation(pairs, episodes, baseline):
    scored = pairs[pairs.scored]
    summary = dict(scope="new_sessions", sessions=pairs.session_id.nunique(), pairs=len(pairs),
                   samples=pairs.samples.sum(), labeled_samples=pairs.labeled_samples.sum(),
                   scored_pairs=len(scored), scored_sessions=scored.session_id.nunique(),
                   lookback_s=LOOKBACK_S, threshold=BASE_THRESHOLD, hold_s=HOLD_S,
                   alerts=pairs.alerts.sum(), motor_hours=pairs.motor_hours.sum(),
                   scored_motor_hours=np.nan)
    summary.update(dict.fromkeys(SCORED_COLUMNS, np.nan))
    if not scored.empty:
        hours = scored.motor_hours.sum()
        for column in ("fault_episodes", "observed_onsets", "detected_within_15s",
                       "false_alerts", "normal_motor_hours"):
            summary[column] = scored[column].sum()
        summary.update(scored_motor_hours=hours, false_per_motor_hour=ratio(summary["false_alerts"], hours),
                       median_delay_s=episodes.delay_s.dropna().astype(float).median(),
                       fault_state_recall=ratio(episodes.active_fault_s.sum(), episodes.fault_s.sum()),
                       **left_censored_metrics(episodes))
    history = baseline.loc[
        baseline.lookback_s.eq(LOOKBACK_S) & baseline.scenario.eq("include_heavy")
        & baseline.evaluation.eq("all")
    ].iloc[0]
    previous = {column: history[column] for column in SCORED_COLUMNS}
    previous.update(scope="train_leave_one_session_out", sessions=history.sessions,
                    scored_sessions=history.sessions, motor_hours=history.motor_hours,
                    scored_motor_hours=history.motor_hours, lookback_s=LOOKBACK_S, hold_s=HOLD_S)
    return pd.DataFrame([summary, previous])


def run(db_path=DEFAULT_DB_PATH, output_dir=OUTPUT, labels_path=None):
    samples = load_samples(db_path, labels_path)
    calibration = pd.read_csv(FOLLOWUP / "comparison_thresholds.csv", dtype={"session_id": str})
    if set(calibration.session_id).intersection(samples.session_id):
        raise ValueError("Phiên đánh giá trùng phiên đã dùng trong phát lại trước")
    pairs, episodes, alerts = score(samples)
    reference = pd.read_csv(FOLLOWUP / "unlabeled_replay.csv", dtype={"session_id": str}, keep_default_na=False)
    comparison = compare_alerts(alerts, reference)
    summary = summarize_evaluation(pairs, episodes, pd.read_csv(FOLLOWUP / "window_comparison.csv"))
    tables = dict(by_session_motor=pairs, episodes=episodes, summary=summary, alert_comparison=comparison)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in tables.items():
        frame.to_csv(output_dir / f"{name}.csv", index=False, encoding="utf-8-sig", float_format="%.9f")
    return tables


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--labels", type=Path, help="CSV nhãn xác nhận theo từng mẫu")
    args = parser.parse_args()
    print(run(args.db, args.output, args.labels)["summary"].to_string(index=False))


if __name__ == "__main__":
    main()
