"""Phân mức cảnh báo sớm và dự báo nhiệt cho một động cơ — một định nghĩa duy nhất.

Mọi phép tính đều *nhân quả*: giá trị tại thời điểm t chỉ dùng mẫu ≤ t. Nhờ vậy chạy trên
toàn bộ lịch sử một lần (build kho, phát lại) cho đúng kết quả mà engine trực tuyến sẽ
cho nếu nhận từng mẫu một.

Mức tăng nhiệt và luật cảnh báo gọi thẳng `src.alerts.replay` (đã kiểm chứng).
Dự báo: Holt tuyến tính trên trung vị 1 s, cập nhật trực tuyến, không cần huấn luyện.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.alerts.replay import MAX_GAP_S, alert_state, temperature_rise
from src.live.settings import FORECAST, SEVERITY, ForecastSettings, SeveritySettings

NORMAL, WATCH, ALERT, CRITICAL, OFFLINE = 0, 1, 2, 3, 4
LEVEL_CODES = ("normal", "watch", "alert", "critical", "offline")
ALARM_LEVELS = (ALERT, CRITICAL)
# Thứ tự ưu tiên hiển thị (cao → thấp): mất tín hiệu là "không biết", xếp sau cảnh báo nhiệt.
DISPLAY_PRIORITY = (CRITICAL, ALERT, OFFLINE, WATCH, NORMAL)
VALID_RANGE = (0, 100)
ETA_WARMUP_S = 10   # Holt cần vài giây sau khi khởi tạo mới cho xu hướng tin được


def priority(level: int) -> int:
    """Số càng nhỏ càng cần chú ý (dùng để sắp xếp)."""
    return DISPLAY_PRIORITY.index(int(level))


# --------------------------------------------------------------------------- #
# Dự báo Holt
# --------------------------------------------------------------------------- #
def per_second(time: np.ndarray, temperature: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Trung vị mỗi giây (bỏ giá trị ngoài [0, 100]); trả về (giây, giá trị)."""
    t = np.asarray(time, float)
    y = np.asarray(temperature, float)
    ok = np.isfinite(y) & (y >= VALID_RANGE[0]) & (y <= VALID_RANGE[1])
    if not ok.any():
        return np.empty(0), np.empty(0)
    s = pd.Series(y[ok]).groupby(np.floor(t[ok])).median()
    return s.index.to_numpy(float), s.to_numpy(float)


def holt(sec: np.ndarray, y: np.ndarray, alpha: float, beta: float, phi: float = 1.0) -> pd.DataFrame:
    """Trạng thái Holt xu hướng tắt dần (mức L, xu hướng T) sau khi nhận giây thứ i.

    Khởi tạo lại khi mất quá 2 giây liên tiếp. `resid` là sai số dự báo một bước,
    `age` là số giây kể từ lần khởi tạo gần nhất. `phi` = 1 là Holt thường.
    """
    n = len(y)
    level, trend, resid, age = (np.full(n, np.nan) for _ in range(4))
    for i in range(n):
        if i == 0 or sec[i] - sec[i - 1] > 2:
            level[i], trend[i], age[i] = y[i], 0.0, 0
            continue
        step = sec[i] - sec[i - 1]
        predicted = level[i - 1] + damped_sum(phi, step) * trend[i - 1]
        resid[i] = y[i] - predicted
        level[i] = alpha * y[i] + (1 - alpha) * predicted
        trend[i] = beta * (level[i] - level[i - 1]) / step + (1 - beta) * phi ** step * trend[i - 1]
        age[i] = age[i - 1] + step
    return pd.DataFrame({"sec": sec, "y": y, "level": level, "trend": trend, "resid": resid, "age": age})


def damped_sum(phi: float, h: np.ndarray | float) -> np.ndarray | float:
    """φ + φ² + … + φ^h — hệ số nhân xu hướng của dự báo h bước."""
    h = np.asarray(h, float)
    if phi >= 1:
        return h
    return phi * (1 - phi ** h) / (1 - phi)


def eta_to_limit(level: np.ndarray, trend: np.ndarray, age: np.ndarray, limit: float,
                 phi: float = 1.0) -> np.ndarray:
    """Số giây dự báo đến khi chạm giới hạn: 0 nếu đã vượt, inf nếu dự báo không bao giờ chạm.

    Giải L + T·S(h) = limit với S(h) = φ(1 − φ^h)/(1 − φ); xu hướng tắt dần nên dự báo
    tiệm cận L + T·φ/(1 − φ) và có thể không bao giờ chạm giới hạn.
    """
    level, trend, age = (np.asarray(a, float) for a in (level, trend, age))
    eta = np.full(len(level), np.inf)
    rising = (trend > 1e-6) & (age >= ETA_WARMUP_S) & (level < limit)
    gap = limit - level[rising]
    if phi >= 1:
        eta[rising] = gap / trend[rising]
    else:
        arg = 1 - gap * (1 - phi) / (trend[rising] * phi)
        with np.errstate(divide="ignore", invalid="ignore"):
            eta[rising] = np.where(arg > 0, np.log(np.where(arg > 0, arg, 1)) / np.log(phi), np.inf)
    eta[level >= limit] = 0.0
    return np.maximum(eta, 0.0)


def forecast_path(states: pd.DataFrame, cfg: ForecastSettings = FORECAST) -> pd.DataFrame:
    """Đường dự báo từ trạng thái cuối, kèm dải tin cậy (z · σ · √h)."""
    if states.empty:
        return pd.DataFrame(columns=["sec", "yhat", "lo", "hi"])
    last = states.iloc[-1]
    recent = states[states.sec > last.sec - cfg.history_s].resid.dropna()
    sigma = float(recent.std()) if len(recent) >= 5 else 0.5
    h = np.arange(1, int(cfg.horizon_s) + 1, dtype=float)
    yhat = last.level + damped_sum(cfg.phi, h) * last.trend
    half = cfg.z * max(sigma, 0.1) * np.sqrt(h)
    return pd.DataFrame({"sec": last.sec + h, "yhat": yhat, "lo": yhat - half, "hi": yhat + half})


def forecast_errors(states: pd.DataFrame, horizon_s: int = FORECAST.eval_horizon_s,
                    phi: float = FORECAST.phi, z: float = FORECAST.z,
                    history_s: float = FORECAST.history_s) -> pd.DataFrame:
    """Đánh giá rolling-origin: dự báo h giây tới tại mỗi giây, so với giá trị thật h giây sau.

    Chỉ so khi cả hai giây cùng một đoạn liên tục và Holt đã qua giai đoạn khởi động.
    Kèm sai số của dự báo "giữ nguyên" (naive) làm mốc so sánh và cờ giá trị thật có nằm
    trong dải tin cậy (z · σ · √h, σ tính trên sai số một bước *trước* gốc dự báo) hay không.
    """
    cols = ["sec", "abs_err", "naive_abs_err", "covered"]
    if states.empty:
        return pd.DataFrame(columns=cols)
    by_sec = states.set_index("sec")
    target = by_sec.reindex(states.sec + horizon_s)
    same_segment = (target.age.to_numpy() - states.age.to_numpy()) == horizon_s
    ok = same_segment & (states.age.to_numpy() >= ETA_WARMUP_S)
    yhat = (states.level + damped_sum(phi, horizon_s) * states.trend).to_numpy()
    actual = target.y.to_numpy()
    resid = pd.Series(states.resid.to_numpy(), index=pd.to_timedelta(states.sec, unit="s"))
    sigma = np.maximum(np.nan_to_num(resid.rolling(f"{history_s}s", min_periods=5).std().to_numpy(),
                                     nan=0.5), 0.1)
    covered = np.abs(actual - yhat) <= z * sigma * np.sqrt(horizon_s)
    return pd.DataFrame({
        "sec": states.sec[ok].to_numpy(),
        "abs_err": np.abs(actual - yhat)[ok],
        "naive_abs_err": np.abs(actual - states.y.to_numpy())[ok],
        "covered": covered[ok],
    }, columns=cols)


# --------------------------------------------------------------------------- #
# Phân mức
# --------------------------------------------------------------------------- #
def held(time: np.ndarray, condition: np.ndarray, hold_s: float) -> np.ndarray:
    """True khi `condition` đúng liên tục ít nhất `hold_s` (cắt ở khoảng hở lớn)."""
    cond = np.asarray(condition, bool)
    if not len(cond):
        return cond
    new_run = cond & np.r_[True, ~cond[:-1] | (np.diff(time) > MAX_GAP_S)]
    first = np.maximum.accumulate(np.where(new_run, np.arange(len(time)), 0))
    return cond & (time - time[first] >= hold_s)


def _run_cummax(time: np.ndarray, condition: np.ndarray, flag: np.ndarray) -> np.ndarray:
    """True từ mẫu `flag` đầu tiên tới hết đợt `condition` liên tục chứa nó (cắt ở khoảng hở lớn)."""
    cond = np.asarray(condition, bool)
    if not len(cond):
        return cond
    run_id = np.cumsum(np.r_[True, ~cond[:-1] | (np.diff(time) > MAX_GAP_S)] & cond | ~cond)
    seen = pd.Series(np.asarray(flag, bool) & cond).groupby(run_id).cummax().to_numpy()
    return cond & seen


def _trailing_max(time: np.ndarray, values: np.ndarray, window_s: float) -> np.ndarray:
    """Max của `values` trong (t − window_s, t] — trễ hồi khi hạ mức."""
    s = pd.Series(values.astype(float), index=pd.to_timedelta(time, unit="s"))
    return s.rolling(f"{window_s}s").max().to_numpy()


def motor_states(time: np.ndarray, temperature: np.ndarray, fc: ForecastSettings = FORECAST) -> pd.DataFrame:
    """Trạng thái Holt theo giây của một chuỗi đo (dùng cho nón dự báo và đánh giá)."""
    sec, ys = per_second(time, temperature)
    return holt(sec, ys, fc.alpha, fc.beta, fc.phi)


def analyze_motor(time: np.ndarray, temperature: np.ndarray, motor_id: int,
                  sev: SeveritySettings = SEVERITY, fc: ForecastSettings = FORECAST) -> pd.DataFrame:
    """Một dòng mỗi mẫu: mức tăng, ETA, cờ cảnh báo của luật gốc và mức sau trễ hồi.

    `time` phải tăng dần (giây). Trả về cột t, temperature, valid, rise, eta_s, rule_alert,
    level_raw, level.
    """
    t = np.asarray(time, float)
    y = np.asarray(temperature, float)
    if len(t) == 0:
        return pd.DataFrame(columns=["t", "temperature", "valid", "rise", "eta_s",
                                     "rule_alert", "level_raw", "level"])
    base = motor_base(t, y, motor_id, sev, fc)
    return classify(base, motor_id, sev)


def motor_base(time: np.ndarray, temperature: np.ndarray, motor_id: int,
               sev: SeveritySettings = SEVERITY, fc: ForecastSettings = FORECAST) -> pd.DataFrame:
    """Phần không phụ thuộc ngưỡng (tính một lần): t, temperature, valid, rise, eta_s."""
    t = np.asarray(time, float)
    y = np.asarray(temperature, float)
    valid = np.isfinite(y) & (y >= VALID_RANGE[0]) & (y <= VALID_RANGE[1])
    rise = temperature_rise(t, y, sev.lookback_s)
    # ETA: trạng thái Holt của giây đã trọn vẹn gần nhất (không nhìn trước trong giây hiện tại).
    sec, ys = per_second(t, y)
    eta = np.full(len(t), np.inf)
    if len(sec):
        st = holt(sec, ys, fc.alpha, fc.beta, fc.phi)
        sec_eta = eta_to_limit(st.level, st.trend, st.age, sev.limit(motor_id), fc.phi)
        idx = np.searchsorted(sec + 1, t, side="right") - 1
        known = idx >= 0
        eta[known] = sec_eta[idx[known]]
    return pd.DataFrame({"t": t, "temperature": y, "valid": valid, "rise": rise, "eta_s": eta})


def classify(base: pd.DataFrame, motor_id: int, sev: SeveritySettings = SEVERITY) -> pd.DataFrame:
    """Phân mức trên kết quả `motor_base` — rẻ, chạy lại được cho từng ngưỡng (what-if)."""
    t = base.t.to_numpy(float)
    y = base.temperature.to_numpy(float)
    valid = base.valid.to_numpy(bool)
    rise = base.rise.to_numpy(float)
    eta = base.eta_s.to_numpy(float)
    limit = sev.limit(motor_id)
    rule_alert = alert_state(t, rise, sev.threshold)

    rising = np.nan_to_num(rise, nan=-np.inf) >= sev.watch_rise
    # ETA chỉ để hiển thị: dự báo chưa thắng mốc "giữ nguyên" nên không được kích hoạt mức.
    watch = held(t, rising, sev.watch_hold_s)
    # Nguy hiểm: vượt giới hạn khi đang tăng nhanh, HOẶC nằm trên giới hạn liên tục over_limit_hold_s
    # (nóng do hệ thống tăng chậm — luật mức tăng 5 s không bao giờ bắt được).
    over = valid & (y > limit)
    critical = (valid & (y >= limit) & rising) | held(t, over, sev.over_limit_hold_s)
    raw = np.select([critical, rule_alert, watch], [CRITICAL, ALERT, WATCH], default=NORMAL)
    # Một đợt liên tục trên giới hạn = một sự cố: đã lên báo động thì giữ ≥ Cảnh báo tới khi xuống
    # dưới giới hạn (không tách đôi khi luật mức tăng tắt trước lúc luật "trên giới hạn" kịp bật).
    raw = np.where(over & _run_cummax(t, over, raw >= ALERT), np.maximum(raw, ALERT), raw)
    level = _trailing_max(t, raw, sev.clear_s).astype(int)

    # Mất tín hiệu: giá trị không hợp lệ kéo dài ≥ stale_s (một mẫu nhiễu lẻ không tính).
    invalid_run = held(t, ~valid, sev.stale_s)
    level = np.where(invalid_run, OFFLINE, level)
    raw = np.where(invalid_run, OFFLINE, raw)
    return pd.DataFrame({"t": t, "temperature": y, "valid": valid, "rise": rise, "eta_s": eta,
                         "rule_alert": rule_alert, "level_raw": raw.astype(int), "level": level})


def alarm_mask(trace: pd.DataFrame) -> np.ndarray:
    """Trạng thái báo động vận hành: mức Cảnh báo hoặc Nguy hiểm (sau trễ hồi)."""
    return trace.level.isin(ALARM_LEVELS).to_numpy()


def alarm_events(trace: pd.DataFrame) -> pd.DataFrame:
    """Mỗi chuỗi báo động liên tiếp là một sự kiện; mốc bắt đầu = mẫu đầu tiên lên mức."""
    cols = ["start_index", "start_s", "end_s", "duration_s", "peak_level", "peak_temp", "peak_rise"]
    mask = alarm_mask(trace)
    if not mask.any():
        return pd.DataFrame(columns=cols)
    starts = np.flatnonzero(mask & ~np.r_[False, mask[:-1]])
    stops = np.flatnonzero(mask & ~np.r_[mask[1:], False]) + 1
    t = trace.t.to_numpy()
    rows = []
    for a, b in zip(starts, stops):
        part = trace.iloc[a:b]
        temps = part.temperature.where(part.valid)
        rows.append(dict(start_index=int(a), start_s=t[a], end_s=t[b - 1], duration_s=t[b - 1] - t[a],
                         peak_level=int(part.level.max()),
                         peak_temp=float(temps.max()) if temps.notna().any() else np.nan,
                         peak_rise=float(part.rise.max()) if part.rise.notna().any() else np.nan))
    return pd.DataFrame(rows, columns=cols)


# --------------------------------------------------------------------------- #
# Ảnh chụp trạng thái hiện tại (trang trực tiếp)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MotorSnapshot:
    motor_id: int
    level: int
    temperature: float
    rise: float
    eta_s: float
    limit: float
    age_s: float
    last_t: float
    raw_level: int = NORMAL     # mức trước trễ hồi; < level nghĩa là đang chờ hạ mức

    @property
    def code(self) -> str:
        return LEVEL_CODES[self.level]

    @property
    def cooling(self) -> bool:
        """Điều kiện đã hết nhưng còn trong thời gian trễ hồi (sắp hạ mức)."""
        return self.level not in (NORMAL, OFFLINE) and self.raw_level < self.level


def snapshot(trace: pd.DataFrame, motor_id: int, now: float,
             sev: SeveritySettings = SEVERITY) -> MotorSnapshot:
    """Trạng thái động cơ tại `now`; không có mẫu mới quá `stale_s` → Mất tín hiệu."""
    limit = sev.limit(motor_id)
    upto = trace[trace.t <= now]
    if upto.empty:
        return MotorSnapshot(motor_id, OFFLINE, np.nan, np.nan, np.inf, limit, np.inf, np.nan, OFFLINE)
    last = upto.iloc[-1]
    good = upto[upto.valid]
    temp = float(good.temperature.iloc[-1]) if len(good) else np.nan
    age = float(now - last.t)
    level = OFFLINE if age > sev.stale_s else int(last.level)
    raw = OFFLINE if age > sev.stale_s else int(last.level_raw)
    return MotorSnapshot(motor_id, level, temp, float(last.rise), float(last.eta_s), limit, age, float(last.t), raw)
