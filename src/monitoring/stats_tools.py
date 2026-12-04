"""Thuật toán thống kê dùng cho EDA và dashboard.

- Tương quan biến rời rạc: ``cramers_v`` (có hiệu chỉnh chệch), ``correlation_ratio`` (η).
- Khuynh hướng: ``mann_kendall`` (kiểm định phi tham số) và ``sen_slope``.
- Tính mùa / chu kỳ: ``dominant_period`` (periodogram + kiểm định Fisher g),
  ``stl_strength`` (độ mạnh xu hướng/mùa theo Hyndman & Athanasopoulos).
- Điểm thay đổi: ``binary_segmentation`` (dịch chuyển trung bình, phạt kiểu BIC).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import signal, stats
from statsmodels.tsa.seasonal import STL


# --------------------------------------------------------------------------- #
# Tương quan cho biến rời rạc
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class AssociationResult:
    statistic: float      # Cramér's V hiệu chỉnh
    chi2: float
    p_value: float
    dof: int


def cramers_v(x: pd.Series, y: pd.Series) -> AssociationResult:
    """Cramér's V có hiệu chỉnh chệch (Bergsma, 2013) và kiểm định χ² độc lập."""
    table = pd.crosstab(x, y)
    if min(table.shape) < 2:
        return AssociationResult(0.0, 0.0, 1.0, 0)
    chi2, p, dof, _ = stats.chi2_contingency(table, correction=False)
    n = table.to_numpy().sum()
    r, k = table.shape
    phi2 = chi2 / n
    phi2_corr = max(0.0, phi2 - (k - 1) * (r - 1) / (n - 1))
    r_corr = r - (r - 1) ** 2 / (n - 1)
    k_corr = k - (k - 1) ** 2 / (n - 1)
    denom = min(k_corr - 1, r_corr - 1)
    v = float(np.sqrt(phi2_corr / denom)) if denom > 0 else 0.0
    return AssociationResult(v, float(chi2), float(p), int(dof))


def correlation_ratio(categories: pd.Series, values: pd.Series) -> float:
    """Tỉ số tương quan η ∈ [0, 1] giữa biến danh mục và biến liên tục."""
    df = pd.DataFrame({"c": categories.to_numpy(), "v": values.to_numpy()}).dropna()
    if df.empty:
        return float("nan")
    grand = df["v"].mean()
    ss_total = ((df["v"] - grand) ** 2).sum()
    if ss_total == 0:
        return 0.0
    g = df.groupby("c", observed=True)["v"].agg(["count", "mean"])
    ss_between = (g["count"] * (g["mean"] - grand) ** 2).sum()
    return float(np.sqrt(ss_between / ss_total))


# --------------------------------------------------------------------------- #
# Khuynh hướng
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MannKendallResult:
    trend: str            # "tăng" | "giảm" | "không rõ"
    s: float
    z: float
    p_value: float
    tau: float
    sen_slope: float      # đơn vị / bước


def sen_slope(x: np.ndarray) -> float:
    """Độ dốc Theil–Sen: trung vị của (x_j − x_i)/(j − i) với mọi i < j."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return float("nan")
    i, j = np.triu_indices(n, k=1)
    return float(np.median((x[j] - x[i]) / (j - i)))


def mann_kendall(x: np.ndarray, alpha: float = 0.05) -> MannKendallResult:
    """Kiểm định Mann–Kendall có hiệu chỉnh phương sai cho giá trị trùng.

    Lưu ý: giả định quan sát độc lập. Chuỗi cảm biến tự tương quan mạnh → nên
    gộp thưa (resample) trước và dùng mức ý nghĩa chặt hơn.
    """
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 4:
        return MannKendallResult("không rõ", 0.0, 0.0, 1.0, 0.0, float("nan"))

    i, j = np.triu_indices(n, k=1)
    s = float(np.sign(x[j] - x[i]).sum())
    _, counts = np.unique(x, return_counts=True)
    ties = counts[counts > 1]
    var_s = (n * (n - 1) * (2 * n + 5) - np.sum(ties * (ties - 1) * (2 * ties + 5))) / 18.0
    if var_s <= 0:
        z = 0.0
    elif s > 0:
        z = (s - 1) / np.sqrt(var_s)
    elif s < 0:
        z = (s + 1) / np.sqrt(var_s)
    else:
        z = 0.0
    p = float(2 * (1 - stats.norm.cdf(abs(z))))
    trend = "không rõ" if p >= alpha else ("tăng" if z > 0 else "giảm")
    tau = s / (0.5 * n * (n - 1))
    return MannKendallResult(trend, s, float(z), p, float(tau), sen_slope(x))


# --------------------------------------------------------------------------- #
# Tính mùa / chu kỳ
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PeriodResult:
    period: float         # cùng đơn vị với 1/fs (giây nếu fs tính theo Hz)
    g_statistic: float
    p_value: float        # Fisher g: H0 = nhiễu trắng (không có chu kỳ)


def dominant_period(
    x: np.ndarray, fs: float = 1.0, min_period: float = 2.0, max_cycles_fraction: float = 1 / 3
) -> PeriodResult:
    """Chu kỳ trội từ periodogram sau khi khử xu hướng tuyến tính.

    Chỉ xét chu kỳ trong [min_period, max_cycles_fraction × độ dài chuỗi] để
    chuỗi chứa ≥ 3 chu kỳ. p-value theo cận trên của kiểm định Fisher g:
    p ≈ m·(1 − g)^(m−1) (chính xác khi p nhỏ).
    """
    x = np.asarray(x, dtype=float)
    if len(x) < 8 or np.nanstd(x) == 0:
        return PeriodResult(float("nan"), float("nan"), 1.0)
    freqs, power = signal.periodogram(signal.detrend(x), fs=fs, window="hann")
    freqs, power = freqs[1:], power[1:]
    periods = 1.0 / freqs
    mask = (periods >= min_period) & (periods <= len(x) / fs * max_cycles_fraction)
    if mask.sum() < 2 or power[mask].sum() == 0:
        return PeriodResult(float("nan"), float("nan"), 1.0)
    p_sel = power[mask]
    k = int(np.argmax(p_sel))
    g = float(p_sel[k] / p_sel.sum())
    m = int(mask.sum())
    p_value = float(min(1.0, m * (1 - g) ** (m - 1)))
    return PeriodResult(float(periods[mask][k]), g, p_value)


@dataclass(frozen=True)
class STLStrength:
    trend_strength: float     # F_T ∈ [0, 1]
    seasonal_strength: float  # F_S ∈ [0, 1]; ≥ 0,64 thường coi là mùa mạnh


def stl_strength(x: np.ndarray, period: int) -> tuple[STLStrength, object]:
    """Phân rã STL và độ mạnh xu hướng / mùa (Hyndman & Athanasopoulos, FPP3 §4.3)."""
    x = np.asarray(x, dtype=float)
    if period < 2 or len(x) < 2 * period:
        raise ValueError("Chuỗi phải dài ít nhất 2 chu kỳ và chu kỳ ≥ 2")
    res = STL(x, period=int(period), robust=True).fit()
    var_r = np.var(res.resid)

    def _strength(component: np.ndarray) -> float:
        denom = np.var(component + res.resid)
        return float(max(0.0, 1 - var_r / denom)) if denom > 0 else 0.0

    return STLStrength(_strength(res.trend), _strength(res.seasonal)), res


# --------------------------------------------------------------------------- #
# Điểm thay đổi
# --------------------------------------------------------------------------- #
def binary_segmentation(
    x: np.ndarray, min_size: int = 10, max_changepoints: int = 5, penalty_scale: float = 2.0
) -> list[int]:
    """Phát hiện điểm thay đổi trung bình bằng phân đoạn nhị phân.

    Chi phí đoạn = tổng bình phương sai lệch quanh trung bình đoạn. Chỉ tách khi
    mức giảm chi phí > penalty_scale · σ² · ln(n) (giống BIC), σ ước lượng bền
    từ MAD của sai phân bậc 1. Trả về chỉ số bắt đầu đoạn mới, đã sắp xếp.
    """
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2 * min_size:
        return []
    diffs = np.diff(x)
    sigma = stats.median_abs_deviation(diffs, scale="normal") / np.sqrt(2)
    if sigma == 0:
        sigma = np.std(diffs) / np.sqrt(2)
    if sigma == 0:
        return []
    penalty = penalty_scale * sigma**2 * np.log(n)

    csum = np.concatenate([[0.0], np.cumsum(x)])
    csum2 = np.concatenate([[0.0], np.cumsum(x * x)])

    def cost(a: int, b: int) -> float:
        s = csum[b] - csum[a]
        return (csum2[b] - csum2[a]) - s * s / (b - a)

    def best_split(a: int, b: int) -> tuple[float, int]:
        if b - a < 2 * min_size:
            return 0.0, -1
        taus = np.arange(a + min_size, b - min_size + 1)
        left = (csum2[taus] - csum2[a]) - (csum[taus] - csum[a]) ** 2 / (taus - a)
        right = (csum2[b] - csum2[taus]) - (csum[b] - csum[taus]) ** 2 / (b - taus)
        gains = cost(a, b) - (left + right)
        k = int(np.argmax(gains))
        return float(gains[k]), int(taus[k])

    segments = [(0, n)]
    changepoints: list[int] = []
    while len(changepoints) < max_changepoints:
        candidates = [(*best_split(a, b), (a, b)) for a, b in segments]
        gain, tau, seg = max(candidates, key=lambda c: c[0])
        if tau < 0 or gain <= penalty:
            break
        changepoints.append(tau)
        segments.remove(seg)
        segments.extend([(seg[0], tau), (tau, seg[1])])
    return sorted(changepoints)
