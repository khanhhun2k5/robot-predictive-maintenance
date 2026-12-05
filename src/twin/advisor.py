"""Hỗ trợ ra quyết định khi động cơ nóng lên — chỉ dùng dữ liệu người điều hành thấy được.

Đầu vào: mẫu cảm biến của động cơ (nhiệt, điện áp) và nhật ký lệnh đã ra. KHÔNG đọc nguyên nhân
ẩn của nhà máy mô phỏng. Các bước:

1. **Đặc trưng chậm**: xu hướng Theil–Sen 45 s trên trung vị 1 s (bền trước xung thoáng qua ≤ 13 s),
   nhiệt nền & điện áp nền (trước 180…90 s), nhiệt dư q̂ = xu hướng + g(T−T_amb)/τ − p_nền·L.
2. **Phân loại**: bình thường / thoáng qua (có xung nhưng không có nguồn nhiệt dai dẳng) /
   theo dõi (có nhiệt dư nhưng cân bằng dự kiến dưới giới hạn) / cần quyết định.
   **Cổng xác nhận**: "cần quyết định" chỉ được giữ khi đã kéo dài ≥ `confirm_s` VÀ xu hướng dài
   `confirm_window_s` vẫn dự kiến vượt giới hạn (trừ khi đã vượt hoặc nhiệt tăng nhanh) — chưa đủ thì
   hạ về "theo dõi" và khuyến nghị chờ, tránh lệnh thừa khi động cơ khỏe ấm dần sát giới hạn.
3. **Chẩn đoán Bayes** nguyên nhân (quá tải, mất làm mát, ma sát): tiên nghiệm × khả năng của sụt
   áp quan sát × khả năng của phản ứng nhiệt sau các lệnh trước đó (hệ thống học từ phản hồi).
4. **Mô phỏng phương án** Monte Carlo: mỗi mẫu rút nguyên nhân theo hậu nghiệm, cường độ theo q̂ ± sai
   số, trễ & hiệu quả chấp hành; tính P(vượt giới hạn), thời gian trên giới hạn, rủi ro ĐC cặp, chi phí.
5. **Chấm kết quả** lệnh sau `eval_after_s`: nhiệt tăng / giữ / giảm và tình hình tốt lên / giữ / tệ đi.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.twin.calibrate import MotorParams
from src.twin.config import (
    ACTION_LABELS,
    ACTIONS,
    CAUSE_LABELS,
    CAUSES,
    TWIN,
    TwinConfig,
)

STATUS_NORMAL, STATUS_TRANSIENT, STATUS_MONITOR, STATUS_DECIDE = "normal", "transient", "monitor", "decide"
STATUS_LABELS = {
    STATUS_NORMAL: "Bình thường",
    STATUS_TRANSIENT: "Nóng thoáng qua — dự kiến tự hết",
    STATUS_MONITOR: "Có nguồn nhiệt dư — đang theo dõi",
    STATUS_DECIDE: "Nóng kéo dài — cần quyết định",
}
VERDICT_LABELS = {"pending": "Đang chờ", "better": "Tốt lên", "same": "Giữ nguyên", "worse": "Tệ đi"}
TREND_LABELS = {"up": "Nhiệt tăng", "flat": "Nhiệt giữ nguyên", "down": "Nhiệt giảm"}
SPIKE_RISE_C = 2.5      # tăng ≥ mức này trong 5 s = có xung (khớp watch_rise)
SIM_DT_S = 1.0


# --------------------------------------------------------------------------- #
# Tiện ích chuỗi đo
# --------------------------------------------------------------------------- #
def per_second(obs: pd.DataFrame, column: str = "temperature") -> pd.Series:
    """Trung vị mỗi giây của mẫu hợp lệ (0…100 °C), chỉ số = giây (tăng dần).

    Viết bằng numpy (sắp xếp theo giây rồi theo giá trị, lấy phần tử giữa mỗi nhóm) — cho kết quả như
    `groupby(...).median()` nhưng nhanh ~10 lần; hàm này chạy nhiều lần mỗi giây trên trang Điều hành.
    """
    temp = obs.temperature.to_numpy(dtype=float)
    ok = (temp >= 0) & (temp <= 100)
    values = temp if column == "temperature" else obs[column].to_numpy(dtype=float)
    if column != "temperature":
        ok &= ~np.isnan(values)
    sec, v = np.floor(obs.t.to_numpy(dtype=float)[ok]), values[ok]
    if not len(sec):
        return pd.Series(dtype=float)
    order = np.lexsort((v, sec))
    sec, v = sec[order], v[order]
    keys, start, count = np.unique(sec, return_index=True, return_counts=True)
    med = 0.5 * (v[start + (count - 1) // 2] + v[start + count // 2])
    return pd.Series(med, index=keys)


def theil_sen(x: np.ndarray, y: np.ndarray, max_points: int = 60, min_sep: float = 0.5) -> tuple[float, float]:
    """(độ dốc, giá trị khớp tại x cuối) — trung vị độ dốc của các cặp điểm cách nhau ≥ `min_sep`·khoảng.

    Chỉ lấy cặp xa nhau vì cảm biến báo số nguyên: nhiệt tăng chậm thành bậc thang, cặp gần nhau
    (cùng một bậc) cho độ dốc 0 và kéo trung vị về 0. Vẫn bền với xung ngắn (ít cặp chứa điểm xung).
    """
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 5:
        return 0.0, float(y[-1]) if len(y) else np.nan
    if len(x) > max_points:
        idx = np.linspace(0, len(x) - 1, max_points).astype(int)
        x, y = x[idx], y[idx]
    i, j = np.triu_indices(len(x), 1)
    dx = x[j] - x[i]
    ok = dx >= min_sep * (x[-1] - x[0])
    if not ok.any():
        ok = dx > 0
    slope = float(np.median((y[j] - y[i])[ok] / dx[ok]))
    intercept = float(np.median(y - slope * (x - x[-1])))
    return slope, intercept


def slope_quantile(x: np.ndarray, y: np.ndarray, q: float, max_points: int = 60, min_sep: float = 0.5) -> float:
    """Phân vị `q` của độ dốc các cặp xa nhau — cận tin cậy thô cho xu hướng Theil–Sen."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 5:
        return 0.0
    if len(x) > max_points:
        idx = np.linspace(0, len(x) - 1, max_points).astype(int)
        x, y = x[idx], y[idx]
    i, j = np.triu_indices(len(x), 1)
    dx = x[j] - x[i]
    ok = dx >= min_sep * (x[-1] - x[0])
    return float(np.quantile((y[j] - y[i])[ok] / dx[ok], q)) if ok.any() else 0.0


def window(series: pd.Series, lo: float, hi: float) -> pd.Series:
    """Phần (lo, hi] của chuỗi; chỉ số tăng dần (như `per_second`) thì cắt bằng tìm nhị phân."""
    idx = series.index
    if idx.is_monotonic_increasing:
        i, j = idx.searchsorted(lo, side="right"), idx.searchsorted(hi, side="right")
        return series.iloc[i:j]
    return series[(idx > lo) & (idx <= hi)]


# --------------------------------------------------------------------------- #
# Điều khiển đã ra lệnh (người điều hành biết) — giá trị danh nghĩa, không phải hiệu quả thật
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Controls:
    load: float = 1.0       # tải hiệu dụng hiện tại (0 khi dừng)
    g: float = 1.0
    stopped: bool = False
    extra: float = 0.0      # phần tải ĐC cặp đang dồn sang (lệnh của động cơ này không gỡ được)
    own_load: float = 1.0   # tải riêng đã đặt (giảm tải / chuyển tải), giữ nguyên cả khi đang dừng

    @property
    def run_load(self) -> float:
        """Tải khi động cơ chạy lại (sau khởi động lại): tải riêng đã đặt + phần ĐC cặp dồn sang."""
        return self.own_load + self.extra

    @property
    def default(self) -> bool:
        return self.load == 1.0 and self.g == 1.0 and not self.stopped


def commanded_controls(records: list, motor_id: int, now: float, cfg: TwinConfig = TWIN) -> Controls:
    a = cfg.actions
    own_load = {m: 1.0 for m in range(1, 7)}
    g, stopped = 1.0, False
    shifted = {m: False for m in range(1, 7)}
    for r in sorted(records, key=lambda r: r.t_cmd):
        if r.t_cmd > now:
            continue
        m = r.motor_id
        if r.action == "reduce_load":
            own_load[m] = a.reduce_to
        elif r.action == "shift_load":
            own_load[m], shifted[m] = a.shift_to, True
        elif r.action == "restore" or (r.action == "maintenance" and now >= r.t_cmd + a.repair_s):
            own_load[m], shifted[m] = 1.0, False
        if m != motor_id:
            continue
        if r.action == "boost_cooling":
            g = a.cooling_boost
        elif r.action == "stop":
            stopped = True
        elif r.action == "maintenance":
            stopped = now < r.t_cmd + a.repair_s
            if not stopped:
                g = 1.0
        elif r.action == "reset":
            stopped = now < r.t_cmd + a.reset_off_s
        elif r.action == "restore":
            g, stopped = 1.0, False
    extra = sum(a.shift_extra for m in range(1, 7) if shifted[m] and a.neighbor(m) == motor_id)
    load = own_load[motor_id] + extra
    return Controls(0.0 if stopped else float(load), g, stopped, float(extra), float(own_load[motor_id]))


# --------------------------------------------------------------------------- #
# Đặc trưng & phân loại
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Features:
    now: float
    t_now: float          # nhiệt hiện tại (khớp Theil–Sen, bền với xung)
    t_raw: float          # trung vị 3 s gần nhất (cả xung)
    t_base: float
    slope: float          # °C/s
    slope_se: float
    q_hat: float          # nhiệt dư °C/s
    sag_mv: float
    spike: bool
    t_ss: float           # nhiệt cân bằng dự kiến nếu giữ nguyên = T + xu hướng·τ (hồi phục bậc nhất)
    t_proj: float         # nhiệt dự kiến sau decision_horizon_s nếu giữ nguyên (xu hướng trung vị)
    n_points: int
    history_s: float
    t_proj_lo: float = np.nan   # như trên nhưng với cận dưới xu hướng (phân vị 25 %) — dùng để kết luận


ONSET_LOOKBACK_S = 600.0   # tìm điểm khởi phát trong ngần này (sự cố kéo dài vẫn giữ nền trước sự cố)


def baseline_window(sec: pd.Series, now: float, cfg: TwinConfig = TWIN) -> tuple[float, float]:
    """Cửa sổ nền neo vào điểm khởi phát: lần cuối nhiệt (trung vị 10 s) còn ở đáy của 300 s gần nhất.

    Neo vào khởi phát (không trượt theo `now`) để giữa sự cố kéo dài, nhiệt & điện áp nền vẫn là
    trạng thái trước sự cố — nếu trượt, sụt áp "biến mất" và chẩn đoán đổi chiều.
    """
    width = cfg.advisor.baseline_window_s[1] - cfg.advisor.baseline_window_s[0]
    recent = window(sec, now - ONSET_LOOKBACK_S, now)
    if len(recent) < 20:
        return now - cfg.advisor.baseline_window_s[1], now - cfg.advisor.baseline_window_s[0]
    smooth = recent.rolling(10, min_periods=3).median()
    floor = float(smooth.min())
    onset = float(smooth.index[smooth <= floor + 1.0].max())
    onset = min(onset, now - cfg.advisor.slope_window_s)
    return onset - width, onset


def features(obs: pd.DataFrame, params: MotorParams, now: float, controls: Controls = Controls(),
             cfg: TwinConfig = TWIN) -> Features:
    adv = cfg.advisor
    sec = window(per_second(obs), now - ONSET_LOOKBACK_S - 200, now)
    if sec.empty:
        return Features(now, np.nan, np.nan, np.nan, 0.0, 0.0, 0.0, 0.0, False, np.nan, np.nan, 0, 0.0)
    recent = window(sec, now - adv.slope_window_s, now)
    slope, t_fit = theil_sen(recent.index.to_numpy(), recent.to_numpy())
    # sai số chuẩn thô của độ dốc: nhiễu lượng tử 1 °C/√12 trên cửa sổ
    span = max(float(recent.index.max() - recent.index.min()), 1.0) if len(recent) else 1.0
    se = 0.29 * np.sqrt(12.0 / max(len(recent), 1)) / span + 0.005
    lo, hi = baseline_window(sec, now, cfg)
    base = window(sec, lo, hi)
    if len(base) < 10:
        base = sec
    t_base = float(np.percentile(base.to_numpy(), 10))
    volt = per_second(obs, "voltage") if "voltage" in obs else pd.Series(dtype=float)
    vb, vn = window(volt, lo, hi), window(volt, now - 10, now)
    sag = float(vb.median() - vn.median()) if len(vb) >= 5 and len(vn) >= 3 else 0.0
    raw = float(window(sec, now - 3, now).median()) if len(window(sec, now - 3, now)) else float(sec.iloc[-1])
    five = window(sec, now - 20, now)
    spike = bool(len(five) >= 6 and (five.diff(5).max() >= SPIKE_RISE_C))
    tau = params.tau_s
    p_base = max(t_base - params.t_amb, 0.0) / tau
    q_hat = slope + controls.g * (t_fit - params.t_amb) / tau - p_base * controls.load
    if controls.stopped:
        q_hat = max(q_hat, 0.0)
    # Hồi phục bậc nhất: xu hướng hiện tại tắt dần với τ_hiệu_dụng = τ/g → không phụ thuộc nhiệt nền
    # (đoạn khởi động máy ấm dần lên không bị coi là lỗi).
    tau_eff = tau / max(controls.g, 1e-6)
    rise = max(slope, 0.0) * tau_eff
    t_ss = t_fit + rise
    grow = 1 - np.exp(-cfg.advisor.decision_horizon_s / tau_eff)
    t_proj = t_fit + rise * grow
    slope_lo = slope_quantile(recent.index.to_numpy(), recent.to_numpy(), 0.25) if len(recent) >= 5 else 0.0
    t_proj_lo = t_fit + max(slope_lo, 0.0) * tau_eff * grow
    history = float(sec.index.max() - sec.index.min())
    return Features(now, t_fit, raw, t_base, slope, float(se), float(q_hat), sag, spike, float(t_ss),
                    float(t_proj), len(recent), history, float(t_proj_lo))


def classify(f: Features, params: MotorParams, cfg: TwinConfig = TWIN) -> str:
    if not np.isfinite(f.t_now) or f.n_points < 10:
        return STATUS_NORMAL
    if f.t_now > params.limit:
        return STATUS_DECIDE
    persistent = (f.q_hat > cfg.advisor.q_min_cps and f.slope > cfg.advisor.trend_eps_cps
                  and f.history_s >= cfg.advisor.min_history_s)
    # Kết luận trên cận dưới xu hướng: động cơ khỏe nằm sát giới hạn (nhiễu ±1 °C) không bị báo nhầm.
    if persistent and f.t_proj_lo > params.limit:
        return STATUS_DECIDE
    if persistent and f.t_now - f.t_base >= 1.5:
        return STATUS_MONITOR
    if f.spike or f.t_raw - f.t_now >= SPIKE_RISE_C:
        return STATUS_TRANSIENT
    return STATUS_NORMAL


def confirmation(obs: pd.DataFrame, params: MotorParams, now: float, f: Features, ctl: Controls,
                 records: list, cfg: TwinConfig = TWIN, persistence: bool = True) -> dict:
    """Cổng xác nhận cho trạng thái "cần quyết định" (gọi khi `classify` trả về STATUS_DECIDE).

    Không giữ trạng thái giữa các lần gọi: độ bền được tính lại từ chính dữ liệu quá khứ (phân loại tại
    now − k·confirm_step_s), nên kết quả không phụ thuộc tần suất làm mới của dashboard hay số phiên mở.

    * Xu hướng dài: Theil–Sen trên (max(now − confirm_window_s, khởi phát), now] — neo vào điểm khởi phát để
      đoạn phẳng trước sự cố không kéo độ dốc xuống (sự cố tăng vừa phải sẽ bị xác nhận muộn); cửa sổ không
      ngắn hơn ½·confirm_window_s để bậc thang cảm biến vẫn không đánh lừa được.
    * Độ bền: n = ⌈confirm_s / bước⌉ mốc phải là "cần quyết định", xét trên n + 1 mốc gần nhất (cho phép lỡ
      đúng 1 mốc) — một mốc nhấp nháy không làm khuyến nghị đã hiện bị rút lại.
    """
    adv = cfg.advisor
    limit = params.limit
    n = int(np.ceil(adv.confirm_s / adv.confirm_step_s - 1e-9))
    out = {"need_s": n * adv.confirm_step_s, "held_s": 0.0, "urgent": False, "long_ok": False,
           "slope_long": np.nan, "t_proj_long": np.nan, "eta_long_s": np.nan, "soon": False,
           "confirmed": False}
    if f.t_now > limit or (f.slope >= adv.urgent_rate_cps and f.t_proj_lo > limit):
        out.update(urgent=True, confirmed=True)
        return out
    sec = window(per_second(obs), now - ONSET_LOOKBACK_S - 200, now)
    _, onset = baseline_window(sec, now, cfg)
    lo = min(max(now - adv.confirm_window_s, onset), now - max(adv.slope_window_s, adv.confirm_window_s / 2))
    part = window(sec, lo, now)
    slope_long = theil_sen(part.index.to_numpy(), part.to_numpy(), max_points=120)[0] if len(part) >= 5 else f.slope
    tau_eff = params.tau_s / max(ctl.g, 1e-6)
    grow = 1 - np.exp(-adv.decision_horizon_s / tau_eff)
    t_proj_long = f.t_now + max(slope_long, 0.0) * tau_eff * grow
    long_ok = bool(t_proj_long > limit + adv.confirm_margin_c)
    eta_long = (limit - f.t_now) / slope_long if slope_long > 0 else np.inf
    out.update(slope_long=float(slope_long), t_proj_long=float(t_proj_long), long_ok=long_ok,
               eta_long_s=float(eta_long))
    if not long_ok:
        return out
    if eta_long <= adv.confirm_eta_s:
        # Xu hướng dài đã xác nhận và sắp chạm giới hạn: chờ đủ confirm_s thì không kịp chấp hành.
        out.update(soon=True, confirmed=True)
        return out
    if not persistence:
        return out
    hits, misses = 0, 0
    for k in range(1, n + 2):
        tk = now - k * adv.confirm_step_s
        fk = features(obs[obs.t <= tk], params, tk, commanded_controls(records, params.motor_id, tk, cfg), cfg)
        if classify(fk, params, cfg) == STATUS_DECIDE:
            hits += 1
        else:
            misses += 1
            if misses > 1:
                break
    out["held_s"] = float(min(hits, n) * adv.confirm_step_s)
    out["confirmed"] = bool(hits >= n)
    return out


# --------------------------------------------------------------------------- #
# Chẩn đoán nguyên nhân
# --------------------------------------------------------------------------- #
def _gauss(x: float, mu: float, sd: float) -> float:
    return float(np.exp(-0.5 * ((x - mu) / sd) ** 2))


def posterior(f: Features, controls: Controls, history: list, obs: pd.DataFrame, now: float,
              cfg: TwinConfig = TWIN) -> dict[str, float]:
    """Hậu nghiệm nguyên nhân. `history`: các lệnh trước trên động cơ này (có `advice['pred_slope']`)."""
    adv = cfg.advisor
    w = dict(adv.prior)
    k = cfg.physics.sag_mv_per_cps
    if f.q_hat > adv.q_min_cps and not controls.stopped:
        expected = {"overload": k * f.q_hat, "friction": 0.5 * k * f.q_hat, "cooling": 0.0}
        for c in CAUSES:
            # q̂ lẫn cả trôi nhiệt danh định → kỳ vọng sụt áp chỉ đúng ±35 %
            sd = float(np.hypot(adv.sag_sd_mv, 0.35 * expected[c]))
            w[c] *= _gauss(f.sag_mv, expected[c], sd)
    sec = per_second(obs)
    for r in history:
        pred = r.advice.get("pred_slope")
        t_end = r.t_cmd + adv.eval_after_s
        if not pred or t_end > now:
            continue
        part = window(sec, r.t_cmd + adv.eval_after_s / 3, t_end)
        if len(part) < 5:
            continue
        observed, _ = theil_sen(part.index.to_numpy(), part.to_numpy())
        for c in CAUSES:
            if c in pred:
                w[c] *= _gauss(observed, pred[c], adv.response_sd_cps)
    total = sum(w.values())
    return {c: w[c] / total for c in CAUSES} if total > 1e-12 else dict(adv.prior)


# --------------------------------------------------------------------------- #
# Mô phỏng phương án
# --------------------------------------------------------------------------- #
@dataclass
class Assessment:
    motor_id: int
    now: float
    status: str
    features: Features
    controls: Controls
    belief: dict[str, float]
    options: pd.DataFrame                         # mỗi phương án một dòng
    paths: dict[str, pd.DataFrame] = field(default_factory=dict)   # sec, p10, p50, p90
    recommended: str = "wait"
    reason: str = ""
    eval_after_s: float = TWIN.advisor.eval_after_s
    gate: dict = field(default_factory=dict)      # kết quả cổng xác nhận (rỗng nếu không xét)

    @property
    def confirming(self) -> bool:
        """Có dấu hiệu cần quyết định nhưng chưa qua cổng xác nhận."""
        return bool(self.gate) and not self.gate.get("confirmed", False)

    @property
    def status_label(self) -> str:
        if self.confirming:
            return (f"Dấu hiệu nóng kéo dài — đang xác nhận "
                    f"({self.gate['held_s']:.0f}/{self.gate['need_s']:.0f} s)")
        return STATUS_LABELS[self.status]

    def advice_for(self, action: str, at: float | None = None) -> dict:
        """Ảnh chụp dự báo lưu kèm lệnh — để chấm kết quả và cập nhật chẩn đoán về sau.

        `at`: thời điểm lệnh thực sự được ra (mặc định lúc đánh giá). Dự báo được đọc tại `at + eval_after_s`,
        đúng mốc mà `evaluate` sẽ đo, kể cả khi người điều hành bấm muộn hơn lúc đánh giá vài giây.
        """
        row = self.options.set_index("action").loc[action]
        path, wait = self.paths[action], self.paths["wait"]
        t_eval = (self.now if at is None else at) + self.eval_after_s
        band = lambda p: [float(np.interp(t_eval, p.sec, p[c])) for c in ("p10", "p50", "p90")]
        wait_band = band(wait)
        return {"status": self.status, "recommended": self.recommended, "belief": dict(self.belief),
                "p_exceed": float(row.p_exceed), "pred_eval": band(path),
                "wait_eval": wait_band[1], "wait_band": wait_band, "pred_slope": dict(row.pred_slope),
                "t_cmd_temp": self.features.t_now, "slope_before": self.features.slope}


def _simulate(action: str, f: Features, p: MotorParams, ctl: Controls, belief: dict[str, float],
              rng: np.random.Generator, cfg: TwinConfig) -> tuple[np.ndarray, np.ndarray, dict[str, float]]:
    """Trả về (đường nhiệt N×H, nguyên nhân mỗi mẫu, hệ số hiệu quả mỗi mẫu)."""
    adv, a = cfg.advisor, cfg.actions
    n = adv.n_samples
    steps = int(adv.horizon_s / SIM_DT_S)
    systemic = f.q_hat > adv.q_min_cps
    causes = rng.choice(list(CAUSES), size=n, p=[belief[c] for c in CAUSES])
    q = np.clip(rng.normal(max(f.q_hat, 0.0), f.slope_se + 0.01, n), 0, None) if systemic else np.zeros(n)
    tau, amb = p.tau_s, p.t_amb
    p_base = max(f.t_base - amb, 0.0) / tau
    L0, g0 = max(ctl.load, 0.05), ctl.g
    q_over = np.where(causes == "overload", q / L0 ** 2, 0.0)
    q_fric = np.where(causes == "friction", q / L0, 0.0)
    excess = max(f.t_now - amb, 0.5)
    inv_k = np.where(causes == "cooling", np.clip(1 - q * tau / (g0 * excess), 1 / 6, 1.0), 1.0)
    if ctl.stopped:          # đang dừng: lỗi điện–cơ không sinh nhiệt, quy hết về làm mát
        inv_k = np.where(q > 0, np.clip(1 - q * tau / (g0 * excess), 1 / 6, 1.0), 1.0)
        q_over = q_fric = np.zeros(n)
    delay = rng.uniform(*a.delay_s, n) if action != "wait" else np.zeros(n)
    eff = rng.uniform(*a.effect_spread, n)
    L = np.full(n, 0.0 if ctl.stopped else ctl.load)
    g = np.full(n, g0)
    T = np.full(n, f.t_now)
    S = np.full(n, max(f.t_raw - f.t_now, 0.0))
    cleared = np.zeros(n, bool)
    off_until = np.full(n, -1.0)
    inrush = rng.uniform(*a.reset_inrush_c, n)
    clear_draw = rng.random(n)
    out = np.empty((n, steps))
    for k in range(steps):
        t = (k + 1) * SIM_DT_S
        on = t >= delay
        if action == "boost_cooling":
            boost = np.where(causes == "cooling", a.cooling_boost_broken, a.cooling_boost)
            g = np.where(on, 1 + (boost - 1) * eff, g)      # giá trị tuyệt đối như nhà máy, không nhân dồn
        elif action == "reduce_load" and not ctl.stopped:
            L = np.where(on, 1 - (1 - a.reduce_to) * eff + ctl.extra, L)
        elif action == "shift_load" and not ctl.stopped:
            L = np.where(on, 1 - (1 - a.shift_to) * eff + ctl.extra, L)
        elif action == "stop":
            L = np.where(on, 0.0, L)
        elif action == "restore":
            L, g = np.where(on, 1.0 + ctl.extra, L), np.where(on, 1.0, g)
        elif action == "reset":
            start = on & (off_until < 0)
            off_until = np.where(start, t + a.reset_off_s, off_until)
            back = (off_until > 0) & (t >= off_until) & (L == 0)
            S = S + np.where(back, inrush, 0.0)
            clear_p = np.array([cfg.incidents.reset_clears[c] for c in causes])
            cleared |= back & (clear_draw < clear_p)
            L = np.where(on & (t < off_until), 0.0, np.where(back, ctl.run_load, L))
        elif action == "maintenance":
            done = t >= delay + a.repair_s
            cleared |= done
            L = np.where(done, 1.0 + ctl.extra, np.where(on, 0.0, L))
            g = np.where(done, 1.0, g)
        fault = ~cleared
        heat = p_base * L + fault * (q_over * L ** 2 + q_fric * L)
        loss = g * (T - amb) * np.where(fault, inv_k, 1.0) / tau
        T = T + SIM_DT_S * (heat - loss)
        S = S - SIM_DT_S * S / cfg.physics.tau_hot_s
        out[:, k] = T + S
    return out, causes, {"eff": float(eff.mean())}


def _neighbor_risk(action: str, nb: tuple[Features, MotorParams] | None, rng: np.random.Generator,
                   cfg: TwinConfig) -> float:
    if action != "shift_load" or nb is None or not np.isfinite(nb[0].t_now):
        return 0.0
    f, p = nb
    a = cfg.actions
    n = cfg.advisor.n_samples
    eff = rng.uniform(*a.effect_spread, n)
    delay = rng.uniform(*a.delay_s, n)
    t = np.arange(1, int(cfg.advisor.horizon_s) + 1)[None, :]
    rise = a.shift_extra * eff[:, None] * max(f.t_base - p.t_amb, 1.0) * (1 - np.exp(-np.clip(t - delay[:, None], 0, None) / p.tau_s))
    path = f.t_now + max(f.slope, 0.0) * t + rise
    return float((path.max(axis=1) > p.limit).mean())


def assess(obs: pd.DataFrame, params: MotorParams, now: float, records: list | None = None,
           neighbor: tuple[pd.DataFrame, MotorParams] | None = None, seed: int = 0,
           cfg: TwinConfig = TWIN, simulate: bool | None = None) -> Assessment:
    """Đánh giá một động cơ tại `now`. `obs`: mẫu cảm biến (t, temperature, voltage) đến `now`, nên dài ≥ 800 s.

    `simulate`: mô phỏng phương án; mặc định chỉ khi có nguồn nhiệt dư (theo dõi / cần quyết định)
    hoặc đang có lệnh khác mặc định — trạng thái bình thường/thoáng qua thì khuyến nghị luôn là chờ.
    """
    records = records or []
    motor_id = params.motor_id
    obs = obs[obs.t <= now]
    ctl = commanded_controls(records, motor_id, now, cfg)
    f = features(obs, params, now, ctl, cfg)
    status = classify(f, params, cfg)
    gate: dict = {}
    if status == STATUS_DECIDE:
        gate = confirmation(obs, params, now, f, ctl, records, cfg)
        if not gate["confirmed"]:
            status = STATUS_MONITOR
    elif status == STATUS_MONITOR and f.history_s >= cfg.advisor.min_history_s:
        # Xu hướng ngắn có thể tạm hụt dưới ngưỡng (bậc cảm biến) giữa một đợt tăng thật: nếu xu hướng dài
        # vẫn báo sắp chạm giới hạn thì giữ "cần quyết định" — khuyến nghị không bị rút lại giữa chừng.
        near = confirmation(obs, params, now, f, ctl, records, cfg, persistence=False)
        if near["soon"]:
            status, gate = STATUS_DECIDE, near
    history = [r for r in records if r.motor_id == motor_id and r.t_cmd >= now - 600]
    belief = posterior(f, ctl, history, obs, now, cfg)
    rng = np.random.default_rng(seed)
    adv = cfg.advisor
    rows, paths = [], {}
    own = [r for r in records if r.motor_id == motor_id and r.t_cmd <= now and r.action != "wait"]
    offered = [a for a in ACTIONS if a != "restore" or (own and own[-1].action != "restore")]
    secs = now + np.arange(1, int(adv.horizon_s / SIM_DT_S) + 1) * SIM_DT_S
    lo_i = int(adv.eval_after_s / 3 / SIM_DT_S)
    hi_i = int(adv.eval_after_s / SIM_DT_S) - 1
    if simulate is None:
        simulate = status in (STATUS_MONITOR, STATUS_DECIDE) or not ctl.default
    nb = None
    if neighbor is not None and simulate:      # đặc trưng ĐC cặp chỉ dùng cho rủi ro chuyển tải trong mô phỏng
        nb_obs, nb_params = neighbor
        nb_obs = nb_obs[nb_obs.t <= now]
        nb = (features(nb_obs, nb_params, now, commanded_controls(records, nb_params.motor_id, now, cfg), cfg),
              nb_params)
    for action in offered if simulate else []:
        if not np.isfinite(f.t_now):
            break
        path, causes, _ = _simulate(action, f, params, ctl, belief, rng, cfg)
        above = path > params.limit
        p10, p50, p90 = np.percentile(path, [10, 50, 90], axis=0)
        paths[action] = pd.DataFrame({"sec": secs, "p10": p10, "p50": p50, "p90": p90})
        slope = (path[:, hi_i] - path[:, lo_i]) / ((hi_i - lo_i) * SIM_DT_S)
        pred_slope = {c: float(np.median(slope[causes == c])) for c in CAUSES if (causes == c).any()}
        nb_risk = _neighbor_risk(action, nb, rng, cfg)
        time_above = float(above.mean(axis=1).mean())
        p_exceed = float(above.any(axis=1).mean())
        excess = float(np.clip(path - params.limit, 0, None).mean())     # °C trên giới hạn, trung bình theo thời gian
        cost = cfg.actions.cost[action]
        loss = adv.exceed_cost * (0.5 * p_exceed + 0.5 * time_above + excess / adv.excess_ref_c
                                  + 0.5 * nb_risk) + cost
        rows.append(dict(action=action, label=ACTION_LABELS[action], p_exceed=p_exceed,
                         time_above_s=time_above * adv.horizon_s, excess_c=excess, nb_risk=nb_risk,
                         t60=float(p50[min(59, len(p50) - 1)]), t_end=float(p50[-1]),
                         cost=cost, loss=loss, pred_slope=pred_slope))
    options = pd.DataFrame(rows, columns=["action", "label", "p_exceed", "time_above_s", "excess_c", "nb_risk", "t60",
                                          "t_end", "cost", "loss", "pred_slope"])
    a = Assessment(motor_id, now, status, f, ctl, belief, options, paths, eval_after_s=adv.eval_after_s, gate=gate)
    _recommend(a, params, cfg)
    return a


def _recommend(a: Assessment, params: MotorParams, cfg: TwinConfig) -> None:
    opts = a.options
    if a.status in (STATUS_NORMAL, STATUS_TRANSIENT) and _restore_is_safe(a):
        a.recommended = "restore"
        a.reason = ("Nhiệt đã ổn định, không có nguồn nhiệt dai dẳng: trở lại vận hành thường để thôi tốn sản lượng "
                    f"(P(vượt giới hạn) khi trở lại {opts.set_index('action').loc['restore', 'p_exceed']:.0%}).")
        return
    if a.status in (STATUS_NORMAL, STATUS_TRANSIENT):
        a.recommended = "wait"
        a.reason = ("Xung nhiệt ngắn, không có nguồn nhiệt dai dẳng (nhiệt dư "
                    f"{a.features.q_hat:+.2f} °C/s). Can thiệp lúc này chỉ tốn sản lượng."
                    if a.status == STATUS_TRANSIENT else "Không có dấu hiệu bất thường.")
        return
    if opts.empty:
        a.recommended, a.reason = "wait", "Chưa đủ dữ liệu để đánh giá phương án."
        return
    wait = opts.set_index("action").loc["wait"]
    best = opts.loc[opts.loss.idxmin()]
    if a.status == STATUS_MONITOR:
        # Chưa xác nhận "cần quyết định" → không khuyến nghị can thiệp; chỉ cho phép trở lại vận hành thường.
        a.recommended = "restore" if best.action == "restore" and not a.gate and _restore_is_safe(a) else "wait"
        a.reason = _monitor_reason(a, params, cfg, best)
        return
    a.recommended = str(best.action)
    cause = max(a.belief, key=a.belief.get)
    parts = [f"Nguyên nhân khả dĩ nhất: {CAUSE_LABELS[cause]} ({a.belief[cause]:.0%})."]
    if a.gate.get("urgent"):
        parts.append("Bỏ qua bước xác nhận vì nhiệt đã vượt hoặc đang tăng nhanh.")
    elif a.gate.get("soon"):
        parts.append(f"Xu hướng 2 phút dự kiến chạm giới hạn sau ≈ {a.gate['eta_long_s']:.0f} s — không chờ đủ "
                     f"{a.gate['need_s']:.0f} s xác nhận.")
    elif a.gate:
        parts.append(f"Đã xác nhận: kéo dài {a.gate['held_s']:.0f} s, xu hướng 2 phút dự kiến "
                     f"{a.gate['t_proj_long']:.1f} °C.")
    if best.action == "wait":
        parts.append(f"Nếu giữ nguyên, xác suất vượt {params.limit:.0f} °C trong {cfg.advisor.horizon_s:.0f} s "
                     f"là {wait.p_exceed:.0%} — chưa đáng đánh đổi sản lượng.")
    else:
        if wait.excess_c > 0.5:
            risk = (f"vượt giới hạn trung bình {best.excess_c:.1f} °C trong {cfg.advisor.horizon_s:.0f} s tới "
                    f"(giữ nguyên: {wait.excess_c:.1f} °C)")
        else:
            risk = f"xác suất vượt giới hạn {best.p_exceed:.0%} (giữ nguyên: {wait.p_exceed:.0%})"
        parts.append(f"{best.label}: {risk}, nhiệt sau 60 s ≈ {best.t60:.0f} °C (giữ nguyên ≈ {wait.t60:.0f} °C), "
                     f"chi phí {best.cost:.0f} điểm.")
        if best.nb_risk > 0:
            parts.append(f"Lưu ý: rủi ro ĐC cặp vượt giới hạn {best.nb_risk:.0%}.")
    a.reason = " ".join(parts)


RESTORE_MAX_P_EXCEED = 0.05


def _restore_is_safe(a: Assessment) -> bool:
    """Đang chạy chế độ khác thường và mô phỏng cho thấy trở lại vận hành thường không đáng ngại."""
    if a.controls.default or a.options.empty or "restore" not in set(a.options.action):
        return False
    o = a.options.set_index("action")
    return bool(o.loc["restore", "p_exceed"] <= RESTORE_MAX_P_EXCEED and o.loc["restore", "loss"] <= o.loc["wait", "loss"])


def _monitor_reason(a: Assessment, params: MotorParams, cfg: TwinConfig, best) -> str:
    g = a.gate
    if a.recommended == "restore":
        return "Không còn nguồn nhiệt đáng ngại: có thể trở lại vận hành thường để thôi tốn sản lượng."
    if not g:
        return (f"Có nhiệt dư {a.features.q_hat:+.2f} °C/s nhưng dự kiến vẫn dưới {params.limit:.0f} °C. "
                "Tiếp tục theo dõi, chưa cần can thiệp.")
    why = []
    if g["held_s"] < g["need_s"]:
        why.append(f"mới kéo dài {g['held_s']:.0f}/{g['need_s']:.0f} s")
    if not g["long_ok"]:
        why.append(f"xu hướng 2 phút chỉ dự kiến {g['t_proj_long']:.1f} °C "
                   f"(cần > {params.limit + cfg.advisor.confirm_margin_c:.1f} °C)")
    text = ("Dấu hiệu nóng kéo dài đang chờ xác nhận — " + ", ".join(why) +
            ". Chưa khuyến nghị can thiệp để tránh lệnh thừa khi nhiệt chỉ nhích theo bậc cảm biến.")
    if best.action not in ("wait", "restore"):
        text += f" Nếu được xác nhận, phương án tốt nhất hiện tại: {best.label}."
    return text


# --------------------------------------------------------------------------- #
# Chấm kết quả lệnh
# --------------------------------------------------------------------------- #
def evaluate(record, obs: pd.DataFrame, now: float, neighbor_alarm: bool = False,
             cfg: TwinConfig = TWIN) -> dict:
    """Kết quả một lệnh sau `eval_after_s`: xu hướng nhiệt và phán quyết so với trước lệnh & 'giữ nguyên'.

    `neighbor_alarm`: ĐC cặp lên mức báo động trong cửa sổ chấm (chỉ tính cho lệnh chuyển tải).
    """
    adv = cfg.advisor
    eps = adv.trend_eps_cps
    t_eval = record.t_cmd + adv.eval_after_s
    if now < t_eval:
        return {"verdict": "pending", "progress": max(0.0, (now - record.t_cmd) / adv.eval_after_s)}
    sec = per_second(obs)
    before = window(sec, record.t_cmd - adv.slope_window_s, record.t_cmd)
    after = window(sec, t_eval - adv.eval_after_s * 2 / 3, t_eval)
    if len(before) < 5 or len(after) < 5:
        return {"verdict": "same", "trend": "flat", "delta": 0.0, "note": "thiếu dữ liệu"}
    s_before, t0 = theil_sen(before.index.to_numpy(), before.to_numpy())
    s_after, t1 = theil_sen(after.index.to_numpy(), after.to_numpy())
    delta = t1 - t0
    trend = "up" if delta >= 1 else "down" if delta <= -1 else "flat"
    wait_eval = record.advice.get("wait_eval", np.nan)
    wait_band = record.advice.get("wait_band")
    # Lệnh "chờ" không được so với chính dự báo của nó: chênh lệch khi đó chỉ là sai số mô hình.
    compare = record.action != "wait" and np.isfinite(wait_eval)
    benefit = float(wait_eval - t1) if compare else 0.0
    if compare and wait_band:
        # Chỉ kết luận theo "giữ nguyên" khi ra ngoài dải dự báo P10–P90 (± 1 °C cảm biến số nguyên),
        # để phán quyết đo hiệu quả của lệnh chứ không đo độ lệch của mô hình.
        clearly_below, clearly_above = t1 < wait_band[0] - 1, t1 > wait_band[2] + 1
    else:
        clearly_below, clearly_above = compare and benefit >= 2, compare and benefit <= -2
    # So với "giữ nguyên" là chính: trong pha đang nóng dốc (τ hàng trăm giây), lệnh đúng vẫn có thể để
    # nhiệt tăng ≥ 2 °C trong 30 s nhưng thấp hơn hẳn so với không làm gì.
    heated = delta >= 2 or (delta >= 1 and s_after > s_before + eps)
    if record.action == "shift_load" and neighbor_alarm:
        verdict = "worse"
    elif clearly_below:
        verdict = "better"
    elif clearly_above or (heated and benefit < 1):
        verdict = "worse"
    elif delta <= -1 or s_after <= -eps:
        verdict = "better"
    else:
        verdict = "same"
    band = record.advice.get("pred_eval")
    hit = bool(band and band[0] - 1 <= t1 <= band[2] + 1)
    return {"verdict": verdict, "trend": trend, "delta": float(delta), "slope_before": s_before,
            "slope_after": s_after, "temp_after": t1, "benefit_vs_wait": benefit, "prediction_hit": hit,
            "neighbor_alarm": bool(neighbor_alarm)}


def describe_outcome(record, outcome: dict) -> str:
    if outcome.get("verdict") == "pending":
        return f"Đang chờ chấm ({outcome['progress']:.0%})"
    text = f"{TREND_LABELS[outcome['trend']]} {outcome['delta']:+.1f} °C → {VERDICT_LABELS[outcome['verdict']]}"
    if outcome.get("neighbor_alarm"):
        text += " (ĐC cặp lên báo động)"
    return text

