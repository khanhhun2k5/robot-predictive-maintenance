"""Đọc config/twin.toml thành các dataclass bất biến (một nguồn tham số cho mô phỏng và tư vấn)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from src.alerts.detector_config import DetectorConfigError
from src.paths import PROJECT_ROOT

TWIN_CONFIG_FILE = PROJECT_ROOT / "config" / "twin.toml"

CAUSES = ("overload", "cooling", "friction")
KINDS = ("transient", *CAUSES)
ACTIONS = ("wait", "boost_cooling", "shift_load", "reduce_load", "reset", "stop", "maintenance", "restore")

CAUSE_LABELS = {"transient": "Thoáng qua (điểm nóng)", "overload": "Quá tải cơ khí",
                "cooling": "Mất làm mát", "friction": "Ma sát / ổ bi"}
ACTION_LABELS = {
    "wait": "Tiếp tục theo dõi", "boost_cooling": "Tăng làm mát", "shift_load": "Chuyển bớt tải sang ĐC cặp",
    "reduce_load": "Giảm tải 40 %", "reset": "Khởi động lại", "stop": "Dừng động cơ",
    "maintenance": "Dừng & gọi bảo trì", "restore": "Trở lại vận hành thường",
}


def _pair(v: list[float], name: str) -> tuple[float, float]:
    if len(v) != 2 or v[0] > v[1]:
        raise DetectorConfigError(f"{name} cần [min, max] với min ≤ max")
    return float(v[0]), float(v[1])


@dataclass(frozen=True)
class PhysicsConfig:
    dt_s: float
    tau_min_s: float
    tau_max_s: float
    tau_hot_s: float
    sag_mv_per_cps: float
    sensor_step: float


@dataclass(frozen=True)
class IncidentConfig:
    transient_amp: tuple[float, float]
    transient_pulse_s: tuple[float, float]
    transient_rate_per_min: float
    systemic_over_limit: tuple[float, float]
    ramp_s: tuple[float, float]
    first_systemic_s: tuple[float, float]
    mtbf_systemic_s: float
    kappa_cooling: tuple[float, float]
    reset_clears: dict[str, float]


@dataclass(frozen=True)
class ActionConfig:
    delay_s: tuple[float, float]
    effect_spread: tuple[float, float]
    cooling_boost: float
    cooling_boost_broken: float
    reduce_to: float
    shift_to: float
    shift_extra: float
    neighbors: tuple[int, ...]
    reset_off_s: float
    reset_inrush_c: tuple[float, float]
    repair_s: float
    cost: dict[str, float]

    def neighbor(self, motor_id: int) -> int:
        return int(self.neighbors[int(motor_id) - 1])


@dataclass(frozen=True)
class AdvisorConfig:
    horizon_s: float
    n_samples: int
    exceed_cost: float
    excess_ref_c: float
    prior: dict[str, float]
    q_min_cps: float
    slope_window_s: float
    baseline_window_s: tuple[float, float]
    sag_sd_mv: float
    response_sd_cps: float
    eval_after_s: float
    trend_eps_cps: float
    decision_horizon_s: float
    min_history_s: float
    confirm_s: float = 30.0
    confirm_step_s: float = 5.0
    confirm_window_s: float = 120.0
    confirm_margin_c: float = 0.5
    urgent_rate_cps: float = 0.06
    confirm_eta_s: float = 60.0


@dataclass(frozen=True)
class TwinConfig:
    physics: PhysicsConfig
    incidents: IncidentConfig
    actions: ActionConfig
    advisor: AdvisorConfig


def load_twin_config(path: Path = TWIN_CONFIG_FILE) -> TwinConfig:
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)
    try:
        ph, inc, act, adv = raw["physics"], raw["incidents"], raw["actions"], raw["advisor"]
        cfg = TwinConfig(
            physics=PhysicsConfig(**{k: float(ph[k]) for k in PhysicsConfig.__dataclass_fields__}),
            incidents=IncidentConfig(
                transient_amp=_pair(inc["transient_amp"], "transient_amp"),
                transient_pulse_s=_pair(inc["transient_pulse_s"], "transient_pulse_s"),
                transient_rate_per_min=float(inc["transient_rate_per_min"]),
                systemic_over_limit=_pair(inc["systemic_over_limit"], "systemic_over_limit"),
                ramp_s=_pair(inc["ramp_s"], "ramp_s"),
                first_systemic_s=_pair(inc["first_systemic_s"], "first_systemic_s"),
                mtbf_systemic_s=float(inc["mtbf_systemic_s"]),
                kappa_cooling=_pair(inc["kappa_cooling"], "kappa_cooling"),
                reset_clears={c: float(inc["reset_clears"][c]) for c in CAUSES},
            ),
            actions=ActionConfig(
                delay_s=_pair(act["delay_s"], "delay_s"),
                effect_spread=_pair(act["effect_spread"], "effect_spread"),
                cooling_boost=float(act["cooling_boost"]),
                cooling_boost_broken=float(act["cooling_boost_broken"]),
                reduce_to=float(act["reduce_to"]), shift_to=float(act["shift_to"]),
                shift_extra=float(act["shift_extra"]),
                neighbors=tuple(int(v) for v in act["neighbors"]),
                reset_off_s=float(act["reset_off_s"]),
                reset_inrush_c=_pair(act["reset_inrush_c"], "reset_inrush_c"),
                repair_s=float(act["repair_s"]),
                cost={a: float(act["cost"][a]) for a in ACTIONS},
            ),
            advisor=AdvisorConfig(
                horizon_s=float(adv["horizon_s"]), n_samples=int(adv["n_samples"]),
                exceed_cost=float(adv["exceed_cost"]), excess_ref_c=float(adv["excess_ref_c"]),
                prior={c: float(adv["prior"][c]) for c in CAUSES},
                q_min_cps=float(adv["q_min_cps"]), slope_window_s=float(adv["slope_window_s"]),
                baseline_window_s=_pair(sorted(adv["baseline_window_s"]), "baseline_window_s"),
                sag_sd_mv=float(adv["sag_sd_mv"]), response_sd_cps=float(adv["response_sd_cps"]),
                eval_after_s=float(adv["eval_after_s"]), trend_eps_cps=float(adv["trend_eps_cps"]),
                decision_horizon_s=float(adv["decision_horizon_s"]), min_history_s=float(adv["min_history_s"]),
                **{k: float(adv[k]) for k in ("confirm_s", "confirm_step_s", "confirm_window_s",
                                              "confirm_margin_c", "urgent_rate_cps", "confirm_eta_s") if k in adv},
            ),
        )
    except KeyError as exc:
        raise DetectorConfigError(f"Thiếu khóa cấu hình {exc} trong {path}") from exc
    a = cfg.actions
    if len(a.neighbors) != 6 or any(a.neighbor(m) == m or not 1 <= a.neighbor(m) <= 6 for m in range(1, 7)):
        raise DetectorConfigError("neighbors cần 6 động cơ cặp khác chính nó, trong 1..6")
    if not (0 < a.reduce_to < 1 and 0 < a.shift_to < 1 and a.cooling_boost >= a.cooling_boost_broken >= 1):
        raise DetectorConfigError("reduce_to, shift_to trong (0, 1); cooling_boost ≥ cooling_boost_broken ≥ 1")
    if cfg.physics.dt_s <= 0 or cfg.physics.tau_hot_s <= cfg.physics.dt_s:
        raise DetectorConfigError("dt_s phải dương và nhỏ hơn tau_hot_s")
    ad = cfg.advisor
    if not 2 <= ad.eval_after_s <= ad.horizon_s:
        raise DetectorConfigError("eval_after_s phải trong [2, horizon_s] (cần ≥ 2 s dữ liệu để chấm, "
                                  "và dải dự báo phải phủ tới lúc chấm)")
    if min(ad.sag_sd_mv, ad.response_sd_cps) <= 0 or ad.n_samples < 1:
        raise DetectorConfigError("sag_sd_mv, response_sd_cps phải dương và n_samples ≥ 1")
    if (ad.confirm_s < 0 or ad.confirm_step_s <= 0 or ad.confirm_window_s < ad.slope_window_s
            or ad.urgent_rate_cps <= 0 or ad.confirm_eta_s < 0):
        raise DetectorConfigError("confirm_s ≥ 0, confirm_step_s > 0, confirm_window_s ≥ slope_window_s, "
                                  "urgent_rate_cps > 0, confirm_eta_s ≥ 0")
    if abs(sum(cfg.advisor.prior.values()) - 1) > 1e-6:
        raise DetectorConfigError("prior các nguyên nhân phải có tổng bằng 1")
    return cfg


TWIN = load_twin_config()
