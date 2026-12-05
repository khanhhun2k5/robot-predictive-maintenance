"""Fixture dùng chung: kho DuckDB tổng hợp có sự cố thật, báo giả và phiên phẳng."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.ingestion.warehouse import MotorWarehouse, build_warehouse

HZ = 10
LENGTH_S = 120


def profile_series(motor: int, kind: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(t, nhiệt, nhãn). kind: 'fault' = tăng nhanh có nhãn lỗi; 'false' = tăng nhanh nhãn 0; 'flat'."""
    t = np.arange(0, LENGTH_S, 1 / HZ)
    y = np.full(len(t), 32.0 + motor)
    label = np.zeros(len(t), int)
    if kind in ("fault", "false"):
        y = y + 1.5 * np.clip(t - 40, 0, 15)
    if kind == "fault":
        label[t >= 40] = 1
    return t, y, label


def _write_raw(root: Path) -> pd.DataFrame:
    rows = []
    for sid, motor_kinds in [("20240301_090000", {1: "fault", 2: "false"}),
                             ("20240302_140000", {1: "flat", 2: "fault"})]:
        folder = root / "train" / sid
        folder.mkdir(parents=True)
        for motor in range(1, 7):
            t, y, label = profile_series(motor, motor_kinds.get(motor, "flat"))
            body = "\n".join(f"{a:.3f},500,{b:.2f},7200,{c}" for a, b, c in zip(t, y, label))
            (folder / f"data_motor_{motor}.csv").write_text(
                "time,position,temperature,voltage,label\n" + body + "\n", encoding="utf-8")
        rows.append({"split": "train", "session_id": sid, "description": "Pick up and place",
                     **{f"motor_{i}_failure": int(i in motor_kinds and motor_kinds[i] == "fault")
                        for i in range(1, 7)}})
    cond = pd.DataFrame(rows)
    cols = [f"motor_{i}_failure" for i in range(1, 7)]
    cond[cols] = cond[cols].astype("Int8")
    return cond


@pytest.fixture(scope="session")
def alert_warehouse(tmp_path_factory: pytest.TempPathFactory) -> MotorWarehouse:
    root = tmp_path_factory.mktemp("kho cảnh báo")
    cond = _write_raw(root)
    db = root / "processed" / "motors.duckdb"
    build_warehouse(db, raw_dir=root, conditions=cond)
    w = MotorWarehouse.open(db, raw_dir=root)
    yield w
    w.close()
