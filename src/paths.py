"""Đường dẫn dùng chung của dashboard, tính từ thư mục gốc dự án."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
MODELS_DIR = PROJECT_ROOT / "artifacts" / "models"

TRAIN_DATA_DIR = RAW_DATA_DIR / "train"
TEST_DATA_DIR = RAW_DATA_DIR / "test"
TRAIN_CONDITIONS_FILE = TRAIN_DATA_DIR / "Test conditions.xlsx"
TEST_CONDITIONS_FILE = TEST_DATA_DIR / "Test conditions.xlsx"
SAMPLE_SUBMISSION_FILE = RAW_DATA_DIR / "sample_submission.csv"
KAGGLE_UTILITY_FILE = RAW_DATA_DIR / "utility.py"
