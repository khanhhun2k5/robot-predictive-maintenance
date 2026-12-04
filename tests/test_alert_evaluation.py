import duckdb
import numpy as np
import pandas as pd
import pytest

from src.alerts.evaluation import compare_alerts, load_samples, score


def test_score_partial_pairs_and_left_censored_episode():
    time = np.arange(0, 50, 0.25)
    temperature = 30 + 6 * (time >= 10) + 6 * (time >= 32) + 6 * (time >= 46)
    label = ((time < 13) | ((time >= 14) & (time < 40)) | (time >= 44)).astype(int)
    labeled = pd.DataFrame(dict(
        split="test", session_id="test-a", motor_id=1, sample_index=np.arange(len(time)),
        elapsed_s=time, temperature=temperature, label=label, label_source="confirmed",
    ))
    partial = labeled.assign(motor_id=2, label=labeled.label.where(time < 20))
    normal = labeled.assign(motor_id=3, label=0)
    pairs, episodes, alerts = score(pd.concat([labeled, partial, normal]))

    assert pairs.scored.tolist() == [True, False, True]
    assert pairs.alerts.tolist() == [3, 3, 3]
    assert pairs.iloc[0].observed_onsets == 2
    assert pairs.iloc[0].detected_within_15s == 1
    assert pairs.iloc[0].median_delay_s == 11
    assert pairs.iloc[0].left_censored_state_recall > 0
    assert pairs.iloc[1][["observed_onsets", "false_alerts", "median_delay_s"]].isna().all()
    assert pairs.iloc[2].false_per_motor_hour == pytest.approx(3 / (49.75 / 3600))
    assert episodes.delay_s.iloc[1:].tolist() == [19, 3]
    assert episodes.iloc[0][["delay_s", "detected_within_15s"]].isna().all()
    assert alerts.loc[alerts.motor_id.eq(2), "label_at_replay"].isna().sum() == 2

    reference = pd.DataFrame(dict(session_id=["test-a"], motor_id=[1], alert_times_s=["33.000000"]))
    comparison = compare_alerts(alerts, reference)
    assert comparison.comparison.value_counts().to_dict() == {"replay_only": 8, "match": 1}


def test_labels_require_unique_matching_sample_and_time(tmp_path):
    db_path = tmp_path / "data.duckdb"
    with duckdb.connect(str(db_path)) as con:
        con.execute("""
            CREATE TABLE samples AS SELECT * FROM (VALUES
                ('test', 'test-a', 1, 0, 0.0, 100.0, 30, NULL),
                ('test', 'test-a', 1, 1, 0.1, 100.1, 30, NULL),
                ('train', 'train-a', 1, 0, 0.0, 100.0, 30, 1)
            ) AS t(split, session_id, motor_id, sample_index, elapsed_s, time_s, temperature, label)
        """)
    labels_path = tmp_path / "confirmed.csv"
    labels = pd.DataFrame(dict(session_id=["test-a"], motor_id=[1], sample_index=[1],
                               elapsed_s=[0.1], label=[0]))
    labels.to_csv(labels_path, index=False)
    samples = load_samples(db_path, labels_path)
    assert len(samples) == 2
    assert pd.isna(samples.label.iloc[0])
    assert samples.label.iloc[1] == 0
    assert samples.label_source.iloc[1] == "CSV: confirmed.csv"

    pd.concat([labels, labels]).to_csv(labels_path, index=False)
    with pytest.raises(pd.errors.MergeError):
        load_samples(db_path, labels_path)
    labels.assign(elapsed_s=0.2).to_csv(labels_path, index=False)
    with pytest.raises(ValueError, match="không khớp"):
        load_samples(db_path, labels_path)
