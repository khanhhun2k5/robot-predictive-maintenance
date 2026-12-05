"""Hình khoa học cho bản sao số và bộ tư vấn (PNG 300 dpi + PDF, phông nhúng, nhãn tiếng Việt).

    python -m src.twin.figures [--seeds 8] [--out reports/twin/figures]

Hình 1  Kiểm chứng mô hình với dữ liệu thật (thoáng qua, nóng hệ thống, độ trung thực hồ sơ).
Hình 2  Phân loại thoáng qua / hệ thống và thời gian báo trước khi vượt giới hạn.
Hình 3  So sánh chính sách trong vòng kín (cần reports/twin/policy_episodes.csv từ `src.twin.evaluate`).
Hình 4  Hậu quả từng lệnh theo nguyên nhân thật — thí nghiệm phản thực tế (rẽ nhánh nhà máy tại cùng thời điểm).
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.ingestion.warehouse import DEFAULT_DB_PATH
from src.reporting.style import PALETTE, publication_style, save_figure
from src.twin import advisor as adv
from src.twin.calibrate import Calibration, profile_fidelity
from src.twin.config import ACTION_LABELS, CAUSE_LABELS, CAUSES, TWIN
from src.twin.evaluate import load_calibration
from src.twin.plant import Plant
from src.twin.scenarios import build_plant

OUT = Path("reports/twin/figures")
STATUS_COLORS = {adv.STATUS_NORMAL: PALETTE["neutral"], adv.STATUS_TRANSIENT: PALETTE["gold_light"],
                 adv.STATUS_MONITOR: PALETTE["gold"], adv.STATUS_DECIDE: PALETTE["red"]}
STATUS_SHORT = {adv.STATUS_NORMAL: "Bình thường", adv.STATUS_TRANSIENT: "Thoáng qua",
                adv.STATUS_MONITOR: "Theo dõi", adv.STATUS_DECIDE: "Cần quyết định"}
VERDICT_COLORS = {"better": PALETTE["green_dark"], "same": PALETTE["neutral"], "worse": PALETTE["red"]}
POLICY_LABELS = {"advisor": "Bộ tư vấn", "wait": "Không can thiệp", "reduce": "Luôn giảm tải",
                 "alarm_stop": "Dừng theo luật cũ"}
POLICY_COLORS = {"advisor": PALETTE["blue"], "wait": PALETTE["grey"], "reduce": PALETTE["teal"],
                 "alarm_stop": PALETTE["red"]}


def _panel(ax, letter: str) -> None:
    ax.text(-0.12, 1.04, letter, transform=ax.transAxes, fontsize=13, fontweight="bold", va="bottom")


def _real_seconds(session: str, motor: int, t0: float, t1: float) -> pd.DataFrame:
    con = duckdb.connect(str(DEFAULT_DB_PATH), read_only=True)
    try:
        return con.execute(
            "SELECT floor(elapsed_s) AS s, median(temperature) AS temp, median(voltage) AS volt FROM samples "
            "WHERE session_id = ? AND motor_id = ? AND elapsed_s BETWEEN ? AND ? "
            "AND temperature BETWEEN 0 AND 100 GROUP BY 1 ORDER BY 1", [session, motor, t0, t1]).df()
    finally:
        con.close()


def _body_response(t: np.ndarray, T0: float, t_amb: float, tau: float, q: float, on: float, off: float,
                   dt: float = 0.1) -> np.ndarray:
    """Thân động cơ bậc nhất cân bằng tại T0, thêm nhiệt dư q (°C/s) trong [on, off)."""
    grid = np.arange(t[0], t[-1] + dt, dt)
    T = np.empty(len(grid))
    x, p0 = T0, (T0 - t_amb) / tau
    for i, s in enumerate(grid):
        T[i] = x
        x += dt * (p0 + (q if on <= s < off else 0.0) - (x - t_amb) / tau)
    return np.interp(t, grid, T)


# --------------------------------------------------------------------------- #
# Hình 1 — kiểm chứng
# --------------------------------------------------------------------------- #
def figure_validation(cal: Calibration, out: Path) -> list[Path]:
    # (a) Thoáng qua thật: phiên 20240426_140055, ĐC1 (66 → 75 → 66 °C).
    real_a = _real_seconds("20240426_140055", 1, 15, 45)
    base = float(real_a.temp.iloc[:5].median())
    peak = float(real_a.temp.max()) - base
    t_peak = float(real_a.s[real_a.temp.idxmax()])
    tau_h = TWIN.physics.tau_hot_s
    best = None
    for dur in np.arange(0.5, 4.01, 0.25):         # chỉ khớp thời lượng xung; biên độ = đỉnh thật
        h = peak / (tau_h * (1 - np.exp(-dur / tau_h)))
        tt = np.arange(15, 45.01, 0.1)
        S = np.zeros(len(tt))
        for i in range(1, len(tt)):
            on = t_peak - dur <= tt[i - 1] < t_peak
            S[i] = S[i - 1] + 0.1 * ((h if on else 0) - S[i - 1] / tau_h)
        sim = base + S
        err = np.sqrt(np.mean((np.interp(real_a.s + 0.5, tt, sim) - real_a.temp) ** 2))
        if best is None or err < best[0]:
            best = (err, dur, tt, sim)
    rmse_a, dur_a, tt_a, sim_a = best

    # (b) Nóng hệ thống thật: phiên 20240325_155003, ĐC1 (đợt lỗi có nhãn dài nhất) — τ, T_amb lấy từ hiệu chỉnh,
    # chỉ khớp nhiệt dư q và khoảng [bật, tắt].
    real_b = _real_seconds("20240325_155003", 1, 0, 240)
    p1 = cal.motor(1)
    T0 = float(real_b.temp.iloc[:5].median())
    t = real_b.s.to_numpy(float) + 0.5
    best = None
    for on in np.arange(0, 15, 1.0):
        for off in np.arange(60, 140, 5.0):
            for q in np.arange(0.05, 0.40, 0.01):
                sim = _body_response(t, T0, p1.t_amb, p1.tau_s, q, on, off)
                err = float(np.sqrt(np.mean((sim - real_b.temp) ** 2)))
                if best is None or err < best[0]:
                    best = (err, on, off, q, sim)
    rmse_b, on_b, off_b, q_b, sim_b = best

    # (c) Độ trung thực hồ sơ tải: MAE chạy hở (không sự cố) mỗi động cơ, mỗi hồ sơ được giữ.
    fid = pd.DataFrame({sid: profile_fidelity(pr, cal.params) for sid, pr in cal.profiles.items()},
                       index=[f"ĐC{m}" for m in range(1, 7)])

    with publication_style(10):
        fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.6), gridspec_kw={"width_ratios": [1, 1.4, 1]})
        ax = axes[0]
        ax.plot(real_a.s + 0.5 - t_peak, real_a.temp, "o", ms=4, color=PALETTE["dark"], label="Đo thật (trung vị 1 s)")
        ax.plot(tt_a - t_peak, sim_a, color=PALETTE["blue"], lw=2, label=f"Điểm nóng τ = {tau_h:g} s")
        ax.set(xlabel="Giây so với đỉnh", ylabel="Nhiệt độ (°C)", title="Nóng thoáng qua")
        ax.text(0.97, 0.95, f"RMSE {rmse_a:.2f} °C\nxung {dur_a:.2f} s", transform=ax.transAxes, ha="right",
                va="top", fontsize=9)
        ax.legend(loc="center right", fontsize=8.5)
        _panel(ax, "a")

        ax = axes[1]
        ax.axvspan(on_b, off_b, color=PALETTE["red_light"], alpha=0.6, lw=0, label="Nhiệt dư (khớp)")
        ax.plot(t, real_b.temp, "o", ms=2.5, color=PALETTE["dark"], label="Đo thật")
        ax.plot(t, sim_b, color=PALETTE["blue"], lw=2,
                label=f"Bản sao số τ = {p1.tau_s:.0f} s (hiệu chỉnh độc lập)")
        ax2 = ax.twinx()
        (vline,) = ax2.plot(t, real_b.volt / 1000, color=PALETTE["gold"], lw=1.2, alpha=0.9, label="Điện áp đo")
        ax2.set_ylabel("Điện áp (V)", color=PALETTE["gold"])
        ax2.tick_params(axis="y", colors=PALETTE["gold"])
        ax2.spines["right"].set_visible(True)
        ax2.grid(False)
        ax.set(xlabel="Giây từ đầu phiên", ylabel="Nhiệt độ (°C)", title="Nóng do hệ thống (ĐC1, 20240325_155003)")
        ax.text(0.98, 0.05, f"q̂ = {q_b:.2f} °C/s · RMSE {rmse_b:.2f} °C", transform=ax.transAxes, ha="right",
                fontsize=9)
        handles, labels = ax.get_legend_handles_labels()
        ax.legend(handles + [vline], labels + [vline.get_label()], loc="upper center", bbox_to_anchor=(0.5, -0.16),
                  ncol=2, fontsize=8.5, frameon=False)
        _panel(ax, "b")

        ax = axes[2]
        width = 0.8 / max(len(fid.columns), 1)
        for k, (sid, col) in enumerate(fid.items()):
            ax.bar(np.arange(6) + (k - (len(fid.columns) - 1) / 2) * width, col, width,
                   color=[PALETTE["blue"], PALETTE["teal"], PALETTE["violet"]][k % 3], label=f"Hồ sơ {sid}")
        ax.axhline(1.0, color=PALETTE["red"], ls="--", lw=1.2)
        ax.text(5.4, 1.02, "ngưỡng loại 1 °C", color=PALETTE["red"], fontsize=8.5, ha="right", va="bottom")
        ax.set_xticks(np.arange(6), fid.index)
        ax.set(ylabel="Sai số tuyệt đối TB (°C)", title="Chạy hở trên hồ sơ tải thật", ylim=(0, 1.25))
        ax.legend(fontsize=8.5, loc="upper left")
        _panel(ax, "c")
        paths = save_figure(fig, "hinh1_kiem_chung_mo_hinh", out)
        plt.close(fig)
    pd.DataFrame([dict(panel="a", rmse_c=rmse_a, pulse_s=dur_a, peak_c=peak),
                  dict(panel="b", rmse_c=rmse_b, q_cps=q_b, on_s=on_b, off_s=off_b, tau_s=p1.tau_s)]
                 ).to_csv(out / "hinh1_so_lieu.csv", index=False)
    return paths


# --------------------------------------------------------------------------- #
# Hình 2 — phân loại & báo trước
# --------------------------------------------------------------------------- #
def status_traces(cal: Calibration, seeds: int, out: Path) -> pd.DataFrame:
    path = out / "trang_thai_theo_thoi_gian.csv"
    if path.exists():
        return pd.read_csv(path)
    rows = []
    jobs = [("transient", 2000 + s) for s in range(seeds)] + \
           [(c, 3000 + s) for c in CAUSES for s in range(seeds)]
    for sc, seed in jobs:
        pl = build_plant(sc, seed, cal)
        faults = [i for i in pl.incidents if i.systemic]
        for t in np.arange(5, 800, 5.0):
            pl.advance_to(t)
            obs = pl.samples(t - 800, t)
            for m in range(1, 7):
                o = obs[obs.motor_id == m]
                a = adv.assess(o, cal.motor(m), t, simulate=False)
                st = [i.start_s for i in faults if i.motor_id == m]
                rows.append(dict(scenario=sc, seed=seed, t=t, motor_id=m, status=a.status,
                                 fault=bool(st) and t >= st[0], start=st[0] if st else np.nan,
                                 temp=float(o[o.t > t - 5].temperature.median()), limit=cal.motor(m).limit,
                                 belief_true=a.belief.get(sc, np.nan)))
        print(f"  trạng thái: {sc} #{seed}", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(path, index=False)
    return df


def lead_times(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (sc, seed, m), g in df[df.fault].groupby(["scenario", "seed", "motor_id"]):
        start = g.start.iloc[0]
        dec = g[g.status == adv.STATUS_DECIDE].t.min()
        over = g[g.temp > g.limit].t.min()
        rows.append(dict(scenario=sc, seed=seed, motor_id=m, decide_after_s=dec - start, over_after_s=over - start,
                         lead_s=over - dec, diag_acc=(g[g.status == adv.STATUS_DECIDE].belief_true >= 0.5).mean()))
    return pd.DataFrame(rows)


def figure_classification(cal: Calibration, df: pd.DataFrame, out: Path) -> list[Path]:
    lead = lead_times(df)
    lead.to_csv(out / "hinh2_bao_truoc.csv", index=False)
    healthy = df[~df.fault]
    share = healthy.groupby("scenario").status.value_counts(normalize=True).unstack().fillna(0)

    # ví dụ: một ca quá tải — động cơ lỗi, và một xung thoáng qua trên động cơ khác
    ex = df[(df.scenario == "overload") & df.fault].groupby(["seed", "motor_id"]).size().idxmax()
    g = df[(df.scenario == "overload") & (df.seed == ex[0]) & (df.motor_id == ex[1])]
    with publication_style(10):
        fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.6), gridspec_kw={"width_ratios": [1.5, 1, 1]})
        ax = axes[0]
        tt = g.t.to_numpy()
        for st, color in STATUS_COLORS.items():
            on = (g.status == st).to_numpy()
            ax.fill_between(tt, 0, 1, where=on, transform=ax.get_xaxis_transform(), color=color,
                            alpha=0.35 if st != adv.STATUS_NORMAL else 0.0, lw=0, step="mid",
                            label=STATUS_SHORT[st] if st != adv.STATUS_NORMAL else None)
        ax.plot(tt, g.temp, color=PALETTE["dark"], lw=1.8, label="Nhiệt đo")
        ax.axhline(g.limit.iloc[0], color=PALETTE["red"], ls="--", lw=1.2, label="Giới hạn")
        start = g.start.iloc[0]
        ax.axvline(start, color=PALETTE["grey"], lw=1, ls=":")
        ax.text(start, 0.02, " khởi phát", transform=ax.get_xaxis_transform(), fontsize=8.5, color=PALETTE["grey"])
        row = lead[(lead.seed == ex[0]) & (lead.motor_id == ex[1]) & (lead.scenario == "overload")].iloc[0]
        ax.annotate("", xy=(start + row.over_after_s, g.limit.iloc[0] + 1.5),
                    xytext=(start + row.decide_after_s, g.limit.iloc[0] + 1.5),
                    arrowprops=dict(arrowstyle="<->", color=PALETTE["blue"], lw=1.4))
        ax.text(start + row.decide_after_s - 4, g.limit.iloc[0] + 1.5, f"báo trước {row.lead_s:.0f} s",
                ha="right", va="center", color=PALETTE["blue"], fontsize=9,
                bbox=dict(facecolor="white", edgecolor="none", pad=1, alpha=0.85))
        ax.set(xlabel="Thời gian mô phỏng (s)", ylabel="Nhiệt độ (°C)",
               title=f"Quá tải trên ĐC{ex[1]}: trạng thái bộ tư vấn")
        ax.legend(fontsize=8, loc="lower right", ncol=2, framealpha=0.95)
        _panel(ax, "a")

        ax = axes[1]
        causes = [c for c in CAUSES if c in set(lead.scenario)]
        data = [lead[lead.scenario == c].lead_s.dropna().to_numpy() for c in causes]
        ax.boxplot(data, widths=0.5, showfliers=False, medianprops=dict(color=PALETTE["blue"], lw=2))
        rng = np.random.default_rng(0)
        for k, d in enumerate(data, start=1):
            ax.scatter(k + rng.uniform(-0.12, 0.12, len(d)), d, s=18, color=PALETTE["blue2"], alpha=0.8, zorder=3)
        ax.axhline(0, color=PALETTE["red"], lw=1)
        missed = int((lead.lead_s <= 0).sum() + lead.decide_after_s.isna().sum())
        ax.set_xticks(range(1, len(causes) + 1), [CAUSE_LABELS[c].replace(" / ", "/\n").replace(" cơ khí", "")
                                                  for c in causes])
        ax.set(ylabel="Báo 'cần quyết định' trước khi vượt (s)", title="Thời gian báo trước")
        ax.text(0.98, 0.97, f"n = {len(lead)} sự cố · bỏ sót {missed}", transform=ax.transAxes, ha="right",
                va="top", fontsize=9)
        _panel(ax, "b")

        ax = axes[2]
        order = [adv.STATUS_NORMAL, adv.STATUS_TRANSIENT, adv.STATUS_MONITOR, adv.STATUS_DECIDE]
        tot = healthy.status.value_counts(normalize=True).reindex(order).fillna(0)
        bottom = 0.0
        for st in order[1:]:
            ax.bar([0], [tot[st] * 100], bottom=bottom, color=STATUS_COLORS[st], width=0.5,
                   label=f"{STATUS_SHORT[st]} {tot[st] * 100:.1f} %")
            bottom += tot[st] * 100
        ax.set_xticks([0], ["Động cơ khỏe"])
        ax.set_xlim(-0.6, 1.6)
        ax.set(ylabel="% thời gian (còn lại: Bình thường)", title="Báo động trên động cơ không lỗi")
        ax.legend(fontsize=8.5, loc="upper right")
        _panel(ax, "c")
        paths = save_figure(fig, "hinh2_phan_loai_va_bao_truoc", out)
        plt.close(fig)
    share.to_csv(out / "hinh2_trang_thai_dong_co_khoe.csv")
    return paths


# --------------------------------------------------------------------------- #
# Hình 3 — chính sách vòng kín
# --------------------------------------------------------------------------- #
def _boot_ci(x: np.ndarray, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    means = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def figure_policies(episodes: pd.DataFrame, out: Path) -> list[Path]:
    pols = [p for p in POLICY_LABELS if p in set(episodes.policy)]
    with publication_style(10):
        fig, axes = plt.subplots(1, 2, figsize=(11, 3.9), gridspec_kw={"width_ratios": [1, 1.3]})
        ax = axes[0]
        rows = []
        for p in pols:
            e = episodes[episodes.policy == p]
            x, y = e.production_cost.to_numpy(), e.degree_seconds_above.to_numpy() / 60
            xm, ym = x.mean(), y.mean()
            (xl, xh), (yl, yh) = _boot_ci(x), _boot_ci(y)
            ax.errorbar(xm, ym, xerr=[[xm - xl], [xh - xm]], yerr=[[ym - yl], [yh - ym]], fmt="o", ms=9,
                        color=POLICY_COLORS[p], capsize=3, lw=1.4, label=POLICY_LABELS[p])
            rows.append(dict(policy=p, cost=xm, cost_lo=xl, cost_hi=xh, excess_degmin=ym, excess_lo=yl,
                             excess_hi=yh, unneeded=e.unneeded_actions.mean(), n=len(e)))
        ax.set_xscale("symlog", linthresh=10)
        ax.set(xlabel="Chi phí sản xuất / ca (điểm, thang symlog)", ylabel="Vượt giới hạn (°C·phút / ca)",
               title="Đánh đổi an toàn – sản lượng")
        ax.legend(fontsize=8.5, loc="upper right")
        _panel(ax, "a")

        ax = axes[1]
        scen = [s for s in ("transient", "overload", "cooling", "friction", "random") if s in set(episodes.scenario)]
        names = {"transient": "Thoáng qua", "overload": "Quá tải", "cooling": "Mất làm mát", "friction": "Ma sát",
                 "random": "Ngẫu nhiên"}
        width = 0.8 / len(pols)
        for k, p in enumerate(pols):
            m = [episodes[(episodes.policy == p) & (episodes.scenario == s)].total_loss.mean() for s in scen]
            ax.bar(np.arange(len(scen)) + (k - (len(pols) - 1) / 2) * width, m, width, color=POLICY_COLORS[p],
                   label=POLICY_LABELS[p])
        ax.set_yscale("symlog", linthresh=10)
        ax.set_xticks(np.arange(len(scen)), [names[s] for s in scen])
        ax.set(ylabel="Tổn thất / ca (điểm, symlog)", title="Tổn thất theo loại sự cố")
        ax.legend(fontsize=8.5, ncol=4, loc="lower left", bbox_to_anchor=(0, 1.08), frameon=False)
        _panel(ax, "b")
        paths = save_figure(fig, "hinh3_so_sanh_chinh_sach", out)
        plt.close(fig)
    pd.DataFrame(rows).to_csv(out / "hinh3_tong_hop_chinh_sach.csv", index=False)
    return paths


# --------------------------------------------------------------------------- #
# Hình 4 — hậu quả lệnh (phản thực tế)
# --------------------------------------------------------------------------- #
CF_ACTIONS = ("wait", "boost_cooling", "reduce_load", "shift_load", "reset", "stop")


def counterfactuals(cal: Calibration, seeds: int, out: Path) -> pd.DataFrame:
    """Tại lần đầu bộ tư vấn báo 'cần quyết định', rẽ nhánh nhà máy và thử từng lệnh; chấm sau 30 s."""
    path = out / "phan_thuc_te_lenh.csv"
    if path.exists():
        return pd.read_csv(path)
    rows = []
    for cause in CAUSES:
        for s in range(seeds):
            pl = build_plant(cause, 4000 + s, cal)
            fault = next(i for i in pl.incidents if i.systemic)
            m = fault.motor_id
            t, a = fault.start_s, None
            while t < fault.start_s + 600:
                t += 5
                pl.advance_to(t)
                o = pl.samples(t - 800, t)
                a = adv.assess(o[o.motor_id == m], cal.motor(m), t, pl.actions, seed=s)
                if a.status == adv.STATUS_DECIDE:
                    break
            if a is None or a.status != adv.STATUS_DECIDE:
                continue
            for action in CF_ACTIONS:
                br: Plant = copy.deepcopy(pl)
                rec = br.act(m, action, a.advice_for(action) if action in a.paths else {})
                br.advance_to(t + TWIN.advisor.eval_after_s + 1)
                obs = br.samples(t - 60, t + TWIN.advisor.eval_after_s + 1)
                nb = TWIN.actions.neighbor(m)
                nb_alarm = False
                if action == "shift_load":
                    from src.live import engine
                    g = obs[obs.motor_id == nb]
                    tr = engine.analyze_motor(g.t.to_numpy(), g.temperature.to_numpy(), nb)
                    before = tr[tr.t <= t].level.isin(engine.ALARM_LEVELS)
                    nb_alarm = bool(tr[tr.t > t].level.isin(engine.ALARM_LEVELS).any()
                                    and not (len(before) and before.iloc[-1]))
                res = adv.evaluate(rec, obs[obs.motor_id == m], br.t, nb_alarm)
                rows.append(dict(cause=cause, seed=4000 + s, motor_id=m, t=t, action=action,
                                 recommended=a.recommended, verdict=res["verdict"], trend=res["trend"],
                                 delta=res["delta"], hit=res.get("prediction_hit"), nb_alarm=nb_alarm))
            print(f"  phản thực tế: {cause} #{4000 + s} → khuyến nghị {a.recommended}", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(path, index=False)
    return df


def figure_consequences(cf: pd.DataFrame, out: Path) -> list[Path]:
    causes = [c for c in CAUSES if c in set(cf.cause)]
    with publication_style(10):
        fig, axes = plt.subplots(1, len(causes) + 1, figsize=(13, 3.9), sharey=False,
                                 gridspec_kw={"width_ratios": [1] * len(causes) + [0.9]})
        for ax, cause, letter in zip(axes, causes, "abc"):
            g = cf[cf.cause == cause]
            for k, action in enumerate(CF_ACTIONS):
                d = g[g.action == action]
                left = 0.0
                for v in ("better", "same", "worse"):
                    share = float((d.verdict == v).mean()) if len(d) else 0.0
                    ax.barh(k, share * 100, left=left, color=VERDICT_COLORS[v], height=0.65,
                            label={"better": "Tốt lên", "same": "Giữ nguyên", "worse": "Tệ đi"}[v] if k == 0 else None)
                    left += share * 100
                med = d.delta.median()
                ax.text(101, k, f"{med:+.1f}°C".replace("-", "−"), va="center", fontsize=8.5)
            ax.set_yticks(range(len(CF_ACTIONS)), [ACTION_LABELS[a].replace(" sang ĐC cặp", "") for a in CF_ACTIONS]
                          if cause == causes[0] else [])
            ax.invert_yaxis()
            ax.set_xlim(0, 100)
            ax.set(xlabel="% lần thử", title=f"Nguyên nhân thật: {CAUSE_LABELS[cause]}")
            ax.grid(axis="y", visible=False)
            _panel(ax, letter)
        axes[0].legend(fontsize=8.5, loc="lower left", bbox_to_anchor=(0, 1.12), ncol=3, frameon=False)

        ax = axes[-1]
        rec = cf[cf.action == cf.recommended]
        rows = []
        for cause in causes:
            r = rec[rec.cause == cause]
            w = cf[(cf.cause == cause) & (cf.action == "wait")]
            rows.append((cause, (r.verdict == "better").mean() if len(r) else np.nan,
                         (w.verdict == "better").mean() if len(w) else np.nan, len(cf[cf.cause == cause].seed.unique())))
        x = np.arange(len(rows))
        short = {"overload": "Quá tải", "cooling": "Mất\nlàm mát", "friction": "Ma sát/\nổ bi"}
        for dx, k, color, label in ((-0.18, 1, PALETTE["blue"], "Theo khuyến nghị"),
                                    (0.18, 2, PALETTE["grey"], "Không can thiệp")):
            vals = np.array([r[k] * 100 for r in rows])
            ax.bar(x + dx, vals, 0.36, color=color, label=label)
            for xi, v in zip(x + dx, vals):
                if np.isfinite(v):
                    ax.text(xi, v + 1.5, f"{v:.0f}", ha="center", va="bottom", fontsize=8)
        ax.set_xticks(x, [short.get(r[0], CAUSE_LABELS[r[0]]) for r in rows])
        ax.set(ylabel="% lần 'Tốt lên' sau 30 s", ylim=(0, 115), title="Khuyến nghị vs chờ")
        ax.legend(fontsize=8.5, loc="upper right", framealpha=0.95)
        _panel(ax, "d")
        paths = save_figure(fig, "hinh4_hau_qua_lenh_theo_nguyen_nhan", out)
        plt.close(fig)
    return paths


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--episodes", type=Path, default=Path("reports/twin/policy_episodes.csv"))
    ap.add_argument("--refresh", action="store_true", help="tính lại dữ liệu trung gian (CSV) thay vì đọc lại")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.refresh:
        for f in ("trang_thai_theo_thoi_gian.csv", "phan_thuc_te_lenh.csv"):
            (args.out / f).unlink(missing_ok=True)
    cal = load_calibration()
    saved = figure_validation(cal, args.out)
    saved += figure_classification(cal, status_traces(cal, args.seeds, args.out), args.out)
    if args.episodes.exists():
        saved += figure_policies(pd.read_csv(args.episodes), args.out)
    else:
        print(f"Bỏ qua hình 3: chưa có {args.episodes} (chạy python -m src.twin.evaluate)")
    saved += figure_consequences(counterfactuals(cal, args.seeds, args.out), args.out)
    for p in saved:
        print(p)


if __name__ == "__main__":
    main()
