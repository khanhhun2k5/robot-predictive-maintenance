"""Kho DuckDB cho dữ liệu cảm biến động cơ.

Đọc 186 tệp CSV **một lần**, chuẩn hóa và gắn cờ chất lượng, lưu vào
``data/processed/motors.duckdb``. Các lần sau truy vấn chạy thẳng trên bảng
DuckDB dạng cột, nhanh hơn nhiều so với đọc lại CSV bằng pandas.

Truy vấn nằm trong ``sql/*.sql``; mỗi khối bắt đầu bằng dòng ``-- name: <tên>``.
Tham số trong SQL viết dạng ``${ten}`` và được thay khi gọi ``MotorWarehouse.query``.

Ví dụ::

    from src.ingestion.warehouse import MotorWarehouse
    wh = MotorWarehouse.open()                 # tự dựng kho nếu chưa có / đã cũ
    wh.query("completeness")                   # -> pandas.DataFrame
    wh.query("histogram", column="temperature", bin_width=1, split="train")
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from string import Template
from typing import Mapping

import duckdb
import pandas as pd

from src.alerts.detector_config import (
    DETECTOR,
    DETECTOR_CONFIG_FILE,
    SCENARIO_KEYS,
    SCENARIO_LABELS,
    DetectorConfig,
)
from src.paths import (
    PROCESSED_DATA_DIR,
    PROJECT_ROOT,
    RAW_DATA_DIR,
    TEST_CONDITIONS_FILE,
    TRAIN_CONDITIONS_FILE,
)

SQL_DIR = PROJECT_ROOT / "sql"
# Mã Python sinh fact cảnh báo: đổi logic thì kho phải build lại (trang lịch sử khớp trang trực tiếp).
FACT_CODE_FILES = (PROJECT_ROOT / "src" / "live" / "engine.py", PROJECT_ROOT / "src" / "live" / "settings.py",
                   PROJECT_ROOT / "src" / "ingestion" / "alert_facts.py",
                   PROJECT_ROOT / "src" / "alerts" / "replay.py")
DEFAULT_DB_PATH = PROCESSED_DATA_DIR / "motors.duckdb"
SETTINGS_FILE = "00_settings.sql"
BUILD_FILE = "01_build_tables.sql"
DIMENSIONS_FILE = "02_dimensions.sql"
FACTS_FILE = "03_facts.sql"
ALERT_FACTS_FILE = "04_alert_facts.sql"
BUILD_FILES = (SETTINGS_FILE, BUILD_FILE, DIMENSIONS_FILE, FACTS_FILE, ALERT_FACTS_FILE)

_NAME_LINE = re.compile(r"^--\s*name:\s*([A-Za-z_]\w*)\s*$", re.MULTILINE)
_FORBIDDEN_IN_PARAM = (";", "--", "/*", "*/")
_N_MOTORS = 6


# --------------------------------------------------------------------------- #
# Đọc và dựng câu SQL
# --------------------------------------------------------------------------- #
def parse_sql_file(path: Path) -> dict[str, str]:
    """Tách một tệp .sql thành ``{tên: câu lệnh}`` theo các dòng ``-- name:``.

    Phần trước khối ``-- name:`` đầu tiên (chú thích đầu tệp) bị bỏ qua.
    """
    text = Path(path).read_text(encoding="utf-8")
    matches = list(_NAME_LINE.finditer(text))
    if not matches:
        raise ValueError(f"{path} không có khối '-- name:' nào")

    blocks: dict[str, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[match.end():end].strip()
        name = match.group(1)
        if name in blocks:
            raise ValueError(f"Trùng tên truy vấn '{name}' trong {path}")
        blocks[name] = body
    return blocks


def render_sql(sql: str, params: Mapping[str, object] | None = None) -> str:
    """Thay ``${tham_so}`` bằng giá trị; từ chối giá trị có thể chèn thêm lệnh SQL.

    Tham số ở đây dùng cho tên cột, số, mã phiên do chính notebook/dashboard
    truyền vào, không dùng cho chuỗi do người dùng cuối nhập.
    """
    params = dict(params or {})
    for key, value in params.items():
        text = str(value)
        if any(token in text for token in _FORBIDDEN_IN_PARAM):
            raise ValueError(f"Giá trị tham số '{key}' chứa ký tự không cho phép: {text!r}")
        params[key] = text

    rendered = Template(sql).safe_substitute(params)
    missing = re.findall(r"\$\{(\w+)\}", rendered)
    if missing:
        raise KeyError(f"Thiếu tham số SQL: {sorted(set(missing))}")
    return rendered


class QueryLibrary:
    """Tập hợp mọi truy vấn có tên trong thư mục ``sql/``."""

    def __init__(self, sql_dir: Path = SQL_DIR) -> None:
        self.sql_dir = Path(sql_dir)
        self._queries: dict[str, str] = {}
        self._source: dict[str, str] = {}
        for path in sorted(self.sql_dir.glob("*.sql")):
            for name, body in parse_sql_file(path).items():
                if name in self._queries:
                    raise ValueError(
                        f"Tên truy vấn '{name}' trùng giữa {self._source[name]} và {path.name}"
                    )
                self._queries[name] = body
                self._source[name] = path.name

    def get(self, name: str) -> str:
        try:
            return self._queries[name]
        except KeyError:
            raise KeyError(f"Không có truy vấn '{name}'. Có: {', '.join(self.names())}") from None

    def names(self, file_name: str | None = None) -> list[str]:
        """Tên truy vấn theo thứ tự xuất hiện, có thể lọc theo tệp."""
        return [n for n in self._queries if file_name is None or self._source[n] == file_name]

    def source_of(self, name: str) -> str:
        return self._source[name]


# --------------------------------------------------------------------------- #
# Điều kiện thử nghiệm (xlsx)
# --------------------------------------------------------------------------- #
def load_conditions(
    train_file: Path = TRAIN_CONDITIONS_FILE,
    test_file: Path = TEST_CONDITIONS_FILE,
) -> pd.DataFrame:
    """Gộp hai bảng ``Test conditions.xlsx`` thành một bảng có cột ``split``."""
    failure_cols = [f"motor_{i}_failure" for i in range(1, _N_MOTORS + 1)]
    frames = []
    for split, path in (("train", train_file), ("test", test_file)):
        df = pd.read_excel(path, sheet_name="Sheet1", dtype={"Test id": str})
        df = df.rename(columns={"Test id": "session_id", "Description": "description"})
        df.columns = [c.strip().lower() if c.lower().startswith("motor_") else c for c in df.columns]
        for col in failure_cols:
            if col not in df.columns:
                df[col] = pd.NA
        df.insert(0, "split", split)
        frames.append(df[["split", "session_id", "description", *failure_cols]])

    out = pd.concat(frames, ignore_index=True)
    out["session_id"] = out["session_id"].astype(str).str.strip()
    out[failure_cols] = out[failure_cols].astype("Int8")
    return out


# --------------------------------------------------------------------------- #
# Dựng kho
# --------------------------------------------------------------------------- #
def _newest_source_mtime(raw_dir: Path) -> float:
    files = [*raw_dir.glob("*/*/data_motor_*.csv"), *raw_dir.glob("*/Test conditions.xlsx")]
    if not files:
        raise FileNotFoundError(f"Không tìm thấy CSV dữ liệu trong {raw_dir}")
    return max(f.stat().st_mtime for f in files)


def is_stale(
    db_path: Path = DEFAULT_DB_PATH,
    raw_dir: Path = RAW_DATA_DIR,
    sql_dir: Path = SQL_DIR,
    config_file: Path = DETECTOR_CONFIG_FILE,
    code_files: tuple[Path, ...] = FACT_CODE_FILES,
) -> bool:
    """Kho chưa có, hoặc cũ hơn dữ liệu gốc / tệp SQL / cấu hình / mã Python sinh fact cảnh báo."""
    db_path = Path(db_path)
    if not db_path.exists():
        return True
    newest_input = max(
        _newest_source_mtime(Path(raw_dir)),
        *((Path(sql_dir) / name).stat().st_mtime for name in BUILD_FILES),
        Path(config_file).stat().st_mtime,
        *(Path(p).stat().st_mtime for p in code_files if Path(p).exists()),
    )
    return db_path.stat().st_mtime < newest_input


def detector_grid(config: DetectorConfig = DETECTOR) -> pd.DataFrame:
    """Lưới (ngưỡng × lookback) của config/detector.toml — nguồn của dim_detector_config."""
    return pd.DataFrame(
        [
            {
                "threshold": float(t), "lookback_s": float(w),
                "smooth_s": float(config.smooth_s), "hold_s": float(config.hold_s),
                "max_gap_s": float(config.max_gap_s), "deadline_s": float(config.deadline_s),
                "is_base_config": t == config.base_threshold and w == config.lookback_s,
            }
            for t, w in config.grid()
        ]
    )


def scenario_rows(config: DetectorConfig = DETECTOR) -> pd.DataFrame:
    """Kịch bản hiệu chỉnh khai báo trong config — nguồn của dim_calibration_scenario."""
    return pd.DataFrame(
        [
            {
                "scenario_key": SCENARIO_KEYS[code],
                "scenario_code": code,
                "scenario_label": SCENARIO_LABELS[code],
                "heavy_in_calibration": code == "include_heavy",
            }
            for code in config.scenarios
        ]
    )


def _git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=PROJECT_ROOT,
                             capture_output=True, text=True, timeout=10, check=True)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def build_fingerprint(sql_dir: Path = SQL_DIR, config_file: Path = DETECTOR_CONFIG_FILE) -> str:
    """SHA-256 của các tệp SQL dựng kho và cấu hình bộ phát hiện."""
    h = hashlib.sha256()
    for path in [*(Path(sql_dir) / name for name in BUILD_FILES), Path(config_file), *FACT_CODE_FILES]:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


def audit_row(raw_dir: Path, sql_dir: Path = SQL_DIR) -> pd.DataFrame:
    """Thông tin lần build cho dim_audit."""
    # DuckDB lưu TIMESTAMP không múi giờ → ghi giờ UTC rồi bỏ tzinfo.
    return pd.DataFrame([{
        "built_at": datetime.now(UTC).replace(tzinfo=None),
        "git_commit": _git_commit(),
        "sql_hash": build_fingerprint(sql_dir),
        "raw_mtime": datetime.fromtimestamp(_newest_source_mtime(Path(raw_dir)), UTC)
        .replace(tzinfo=None),
    }])


def _run_file(con: duckdb.DuckDBPyConnection, path: Path, params: Mapping[str, object]) -> None:
    for body in parse_sql_file(path).values():
        con.execute(render_sql(body, params))


def build_warehouse(
    db_path: Path = DEFAULT_DB_PATH,
    raw_dir: Path = RAW_DATA_DIR,
    conditions: pd.DataFrame | None = None,
    sql_dir: Path = SQL_DIR,
) -> Path:
    """Đọc CSV + xlsx một lần và ghi các bảng ``samples``, ``conditions``,
    ``condition_failures``, view ``samples_enriched`` và các bảng ``dim_*``
    (sql/02_dimensions.sql), các bảng ``fact_*`` cấp mẫu (sql/03_facts.sql), fact
    cảnh báo sớm và view mart (sql/04_alert_facts.sql, nguồn từ src.ingestion.alert_facts)
    vào ``db_path``."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".building.duckdb")
    tmp_path.unlink(missing_ok=True)

    conditions_df = load_conditions() if conditions is None else conditions
    params = {
        "raw_dir": Path(raw_dir).resolve().as_posix(),
        "processed_dir": db_path.parent.resolve().as_posix(),
        "heavy_session": DETECTOR.heavy_session,
    }
    con = duckdb.connect(str(tmp_path))
    try:
        _run_file(con, Path(sql_dir) / SETTINGS_FILE, params)
        con.register("conditions_src", conditions_df)
        _run_file(con, Path(sql_dir) / BUILD_FILE, params)
        con.unregister("conditions_src")
        con.register("detector_src", detector_grid())
        con.register("scenario_src", scenario_rows())
        con.register("audit_src", audit_row(raw_dir, sql_dir))
        _run_file(con, Path(sql_dir) / DIMENSIONS_FILE, params)
        con.unregister("detector_src")
        con.unregister("scenario_src")
        con.unregister("audit_src")
        _run_file(con, Path(sql_dir) / FACTS_FILE, params)
        # Import muộn: alert_facts → engine → replay → warehouse (tránh import vòng).
        from src.ingestion.alert_facts import register_sources
        registered = register_sources(con)
        _run_file(con, Path(sql_dir) / ALERT_FACTS_FILE, params)
        for name in registered:
            con.unregister(name)
        con.execute("CHECKPOINT")
    finally:
        con.close()

    # Ghi ra tệp tạm rồi đổi tên → không để lại kho dựng dở nếu lỗi giữa chừng.
    tmp_path.replace(db_path)
    return db_path


class MotorWarehouse:
    """Kết nối chỉ-đọc tới kho DuckDB + thư viện truy vấn có tên."""

    def __init__(self, con: duckdb.DuckDBPyConnection, library: QueryLibrary) -> None:
        self.con = con
        self.library = library
        _run_file(con, library.sql_dir / SETTINGS_FILE, {})

    @classmethod
    def open(
        cls,
        db_path: Path = DEFAULT_DB_PATH,
        rebuild: bool = False,
        raw_dir: Path = RAW_DATA_DIR,
        sql_dir: Path = SQL_DIR,
    ) -> "MotorWarehouse":
        if rebuild or is_stale(db_path, raw_dir):
            build_warehouse(db_path, raw_dir, sql_dir=sql_dir)
        con = duckdb.connect(str(db_path), read_only=True)
        return cls(con, QueryLibrary(sql_dir))

    def query(self, name: str, **params: object) -> pd.DataFrame:
        """Chạy truy vấn có tên, trả về DataFrame."""
        return self.con.execute(render_sql(self.library.get(name), params)).df()

    def sql(self, text: str, **params: object) -> pd.DataFrame:
        """Chạy SQL tự viết (vẫn hỗ trợ ``${tham_so}``)."""
        return self.con.execute(render_sql(text, params)).df()

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "MotorWarehouse":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
