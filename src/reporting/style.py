"""Phong cách matplotlib cho báo cáo và hàm lưu hình, bảng.

Hình được lưu cùng tên gốc ở nhiều định dạng: PNG 300 dpi để chèn slide,
PDF vector (phông nhúng dạng TrueType, giữ được dấu tiếng Việt) để in báo cáo.
Bảng được lưu thành CSV UTF-8 có BOM (mở đúng dấu trong Excel) và Markdown.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator

import matplotlib as mpl
import pandas as pd

from src.paths import PROJECT_ROOT

FIGURES_DIR = PROJECT_ROOT / "reports" / "figures"
TABLES_DIR = PROJECT_ROOT / "reports" / "tables"

# Xanh = đối tượng chính, đỏ = bất thường/đối chứng, trung tính = nền.
PALETTE = {
    "blue": "#0F4D92", "blue2": "#3775BA", "teal": "#42949E", "green": "#8BCF8B",
    "green_dark": "#3E8E41", "violet": "#9A4D8E", "red": "#B64342",
    "red_light": "#F6CFCB", "gold": "#E0A030", "gold_light": "#FBE3B0",
    "neutral": "#CFCECE", "grey": "#767676", "dark": "#272727",
}
MOTOR_COLORS = {1: "#0F4D92", 2: "#42949E", 3: "#5FAF5F", 4: "#9A4D8E", 5: "#E0A030", 6: "#B64342"}
LABEL_COLORS = {0: PALETTE["blue2"], 1: PALETTE["red"]}

FIGURE_FORMATS = ("png", "pdf")
SUPPORTED_FIGURE_FORMATS = {"png", "pdf", "svg", "eps", "jpg", "jpeg", "tif", "tiff"}
TABLE_FORMATS = ("csv", "md")
SUPPORTED_TABLE_FORMATS = {"csv", "md", "tex", "xlsx"}


def apply_publication_style(font_size: float = 10.5) -> None:
    """Đặt rcParams toàn cục (dùng trong notebook): xem `publication_rc`."""
    mpl.rcParams.update(publication_rc(font_size))


@contextmanager
def publication_style(font_size: float = 10.5) -> Iterator[None]:
    """Áp phong cách chỉ trong khối `with`, không đổi rcParams của tiến trình gọi."""
    with mpl.rc_context(publication_rc(font_size)):
        yield


def publication_rc(font_size: float = 10.5) -> dict:
    """rcParams: phông Arial có dấu tiếng Việt, bỏ viền trên/phải, phông nhúng trong PDF."""
    return {
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans", "sans-serif"],
        "font.size": font_size,
        "axes.titlesize": font_size + 1.5, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "axes.labelsize": font_size, "axes.linewidth": 1.1,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.alpha": 0.25, "grid.linestyle": "--", "grid.linewidth": 0.6,
        "xtick.labelsize": font_size - 1, "ytick.labelsize": font_size - 1,
        "xtick.major.width": 1.1, "ytick.major.width": 1.1,
        "legend.frameon": False, "legend.fontsize": font_size - 1.5,
        "lines.linewidth": 1.8,
        "figure.dpi": 110, "savefig.dpi": 300, "savefig.facecolor": "white",
        "figure.constrained_layout.use": True,
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
        "axes.unicode_minus": True,
    }


def _base_path(name: str | Path, directory: Path | None, default: Path, supported: set[str]) -> Path:
    # Chỉ bỏ đuôi khi là định dạng đã biết: "nguong_v1.5" vẫn giữ nguyên tên.
    stem = Path(name)
    if stem.suffix.lower().lstrip(".") in supported:
        stem = stem.with_suffix("")
    return stem if stem.is_absolute() else (directory or default) / stem


def _formats(formats: Iterable[str], supported: set[str]) -> list[str]:
    result = [f.lower().lstrip(".") for f in formats]
    unknown = sorted(set(result) - supported)
    if not result or unknown:
        raise ValueError(f"Định dạng không hỗ trợ: {unknown or 'rỗng'}; dùng {sorted(supported)}")
    return list(dict.fromkeys(result))


def _markdown(frame: pd.DataFrame, index: bool, float_format: str) -> str:
    # Chỉ định dạng cột số thực; cột chuỗi (vd. "175.144750 | 40.199510") giữ nguyên, ô trống → "—".
    if not len(frame.columns):
        return ""
    text = frame.copy()
    for column in text.columns:
        values = text[column]
        if pd.api.types.is_float_dtype(values):
            text[column] = [("—" if pd.isna(v) else float_format % v) for v in values]
        else:
            text[column] = values.astype(object).where(values.notna(), "—").astype(str)
    return text.to_markdown(index=index, disable_numparse=True)


def save_figure(fig, name: str | Path, directory: Path | None = None,
                formats: Iterable[str] = FIGURE_FORMATS, dpi: int = 300) -> list[Path]:
    """Lưu `fig` thành `<directory>/<name>.<định dạng>` cho mỗi định dạng; trả về danh sách đường dẫn."""
    fmts = _formats(formats, SUPPORTED_FIGURE_FORMATS)
    base = _base_path(name, directory, FIGURES_DIR, SUPPORTED_FIGURE_FORMATS)
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = []
    for fmt in fmts:
        path = base.with_name(f"{base.name}.{fmt}")
        fig.savefig(path, dpi=dpi, bbox_inches="tight", pad_inches=0.05,
                    metadata={"Creator": None} if fmt == "pdf" else None)
        paths.append(path)
    return paths


def save_table(frame: pd.DataFrame, name: str | Path, directory: Path | None = None,
               formats: Iterable[str] = TABLE_FORMATS, caption: str | None = None,
               float_format: str = "%.6g", index: bool = False) -> list[Path]:
    """Lưu bảng ở các định dạng csv/md/tex/xlsx; Markdown có dòng tiêu đề nếu có `caption`."""
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("save_table cần pandas.DataFrame")
    fmts = _formats(formats, SUPPORTED_TABLE_FORMATS)
    base = _base_path(name, directory, TABLES_DIR, SUPPORTED_TABLE_FORMATS)
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = []
    for fmt in fmts:
        path = base.with_name(f"{base.name}.{fmt}")
        if fmt == "csv":
            frame.to_csv(path, index=index, encoding="utf-8-sig", float_format=float_format)
        elif fmt == "md":
            body = _markdown(frame, index, float_format)
            text = (f"**{caption}**\n\n" if caption else "") + body + "\n"
            path.write_text(text, encoding="utf-8")
        elif fmt == "tex":
            path.write_text(frame.to_latex(index=index, caption=caption, float_format=float_format.__mod__),
                            encoding="utf-8")
        else:
            frame.to_excel(path, index=index)
        paths.append(path)
    return paths
