"""Kiểm thử lưu hình và bảng dùng chung."""

import numpy as np
import pandas as pd
import pytest
from matplotlib.figure import Figure

from src.reporting import apply_publication_style, publication_style, save_figure, save_table


def _figure():
    fig = Figure(figsize=(3, 2))
    ax = fig.add_subplot()
    ax.plot([0, 1], [1, 2], label="Nhiệt độ tăng – động cơ")
    ax.set_title("Mức tăng nhiệt độ")
    return fig


def test_save_figure_writes_png_and_embedded_font_pdf(tmp_path):
    apply_publication_style()
    paths = save_figure(_figure(), "hình_thử.png", directory=tmp_path)

    assert [p.name for p in paths] == ["hình_thử.png", "hình_thử.pdf"]
    assert paths[0].read_bytes().startswith(b"\x89PNG")
    pdf = paths[1].read_bytes()
    assert pdf.startswith(b"%PDF")
    assert b"/FontFile2" in pdf  # TrueType nhúng (pdf.fonttype = 42), giữ dấu tiếng Việt


def test_save_figure_rejects_unknown_or_empty_formats(tmp_path):
    with pytest.raises(ValueError, match="webp"):
        save_figure(_figure(), "x", directory=tmp_path, formats=["png", "webp"])
    with pytest.raises(ValueError):
        save_figure(_figure(), "x", directory=tmp_path, formats=[])
    assert not list(tmp_path.iterdir())


def test_save_figure_deduplicates_formats_and_accepts_absolute_path(tmp_path):
    paths = save_figure(_figure(), tmp_path / "sub" / "abs", formats=[".PNG", "png"])
    assert paths == [tmp_path / "sub" / "abs.png"]
    assert paths[0].is_file()


def test_save_table_csv_bom_and_markdown_with_missing_values(tmp_path):
    frame = pd.DataFrame({"Phiên": ["20240325_155003", "b"], "Trễ (s)": [2.000278, np.nan]})
    csv, md = save_table(frame, "bảng", directory=tmp_path, caption="Bảng thử – có dấu")

    assert csv.read_bytes().startswith(b"\xef\xbb\xbf")
    back = pd.read_csv(csv, encoding="utf-8-sig", dtype={"Phiên": str})
    assert back["Phiên"].tolist() == ["20240325_155003", "b"]
    assert back["Trễ (s)"].isna().tolist() == [False, True]
    text = md.read_text(encoding="utf-8")
    assert text.startswith("**Bảng thử – có dấu**")
    assert "—" in text and "nan" not in text


def test_save_table_handles_empty_frame_and_rejects_non_frame(tmp_path):
    csv, md = save_table(pd.DataFrame(columns=["a", "b"]), "rỗng", directory=tmp_path)
    assert pd.read_csv(csv, encoding="utf-8-sig").columns.tolist() == ["a", "b"]
    assert md.is_file()
    with pytest.raises(TypeError):
        save_table([1, 2], "x", directory=tmp_path)
    with pytest.raises(ValueError):
        save_table(pd.DataFrame({"a": [1]}), "x", directory=tmp_path, formats=["json"])


def test_dotted_names_keep_their_suffix_and_bad_format_creates_no_folder(tmp_path):
    paths = save_figure(_figure(), "nguong_v1.5", directory=tmp_path, formats=["png"])
    assert paths == [tmp_path / "nguong_v1.5.png"]
    with pytest.raises(ValueError):
        save_figure(_figure(), "sub/x", directory=tmp_path, formats=["webp"])
    assert not (tmp_path / "sub").exists()


def test_markdown_keeps_text_columns_verbatim(tmp_path):
    frame = pd.DataFrame({"alert_times_s": ["175.144750 | 1234.567890", ""], "rate": [0.4533031, 2.0]})
    _, md = save_table(frame, "t", directory=tmp_path, float_format="%.3f")
    text = md.read_text(encoding="utf-8")
    assert "175.144750 | 1234.567890" in text and "0.453" in text and "0.4533031" not in text


def test_publication_style_context_restores_global_rcparams():
    import matplotlib as mpl
    before = mpl.rcParams["axes.spines.top"], mpl.rcParams["pdf.fonttype"]
    with publication_style():
        assert mpl.rcParams["pdf.fonttype"] == 42
        assert mpl.rcParams["axes.spines.top"] is False
    assert (mpl.rcParams["axes.spines.top"], mpl.rcParams["pdf.fonttype"]) == before
