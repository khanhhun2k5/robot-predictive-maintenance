"""Trang 8 — Kho & pipeline: dữ liệu đi qua những tầng nào, mỗi tầng bao nhiêu dòng, build lúc nào?"""

import streamlit as st

from src.dashboard import cache
from src.dashboard import components as ui
from src.dashboard import theme as th

cache.page_header("Kho & pipeline", "Dữ liệu đi qua những tầng nào, mỗi tầng bao nhiêu dòng, build lúc nào?")

counts = cache.q("table_counts").set_index("table")
audit = cache.q("audit")
n = counts.rows


def c(name: str) -> str:
    return th.count(n[name])


k = st.columns(4)
k[0].html(ui.kpi_html("Tệp CSV nguồn", th.count(cache.q("raw_file_count")), f"{len(cache.q('session_info'))} phiên × 6 động cơ"))
k[1].html(ui.kpi_html("Dòng đã nạp", th.count(audit.rows_loaded), f"{th.count(audit.rows_flagged)} dòng gắn cờ"))
k[2].html(ui.kpi_html("Bảng dimension / fact", f"{(counts.group == 'Dimension').sum()} / {(counts.group == 'Fact').sum()}",
                      "Mô hình chiều Kimball"))
k[3].html(ui.kpi_html("Lần build", audit.built_at.strftime("%d/%m %H:%M"), f"UTC · commit {audit.git_commit}"))

st.markdown('<div class="pm-q">Luồng ETL (số trên mỗi nút = số dòng)</div>', unsafe_allow_html=True)
ink, ink2, card, line = th.color("ink.primary"), th.color("ink.secondary"), th.color("surface.raised"), th.color("chart.axis")
st.graphviz_chart(f"""
digraph {{
  rankdir=LR; bgcolor="transparent"; nodesep=0.25; ranksep=0.5;
  node [shape=box style="rounded,filled" fillcolor="{card}" color="{line}" fontcolor="{ink}" fontname="Arial" fontsize=10];
  edge [color="{ink2}" arrowsize=0.6];
  subgraph cluster_src {{ label="Nguồn (landing)"; fontcolor="{ink2}"; color="{line}";
    csv [label="186 CSV 10 Hz\\ndata/raw"]; xlsx [label="Test conditions.xlsx"]; toml [label="detector.toml\\nngưỡng, giới hạn"];
    live [label="data/live\\nbộ ghi robot"]; }}
  subgraph cluster_stg {{ label="Staging + màn lọc chất lượng"; fontcolor="{ink2}"; color="{line}";
    samples [label="samples\\n{c('samples')}"]; cond [label="conditions\\n{c('conditions')}"]; }}
  subgraph cluster_dw {{ label="Kho chiều (DuckDB)"; fontcolor="{ink2}"; color="{line}";
    dims [label="8 dim_* + outrigger\\n{th.count(n[[t for t in counts.index if t.startswith('dim_')]].sum())} dòng"];
    fs [label="fact_sample\\n{c('fact_sample')}"]; fq [label="fact_quality_event\\n{c('fact_quality_event')}"];
    fcov [label="fact_coverage\\n{c('fact_coverage')}"];
    eng [label="engine cảnh báo sớm\\n(src/live)" fillcolor="#1757ac"];
    fms [label="fact_motor_second\\n{c('fact_motor_second')}"]; fae [label="fact_alert_event\\n{c('fact_alert_event')}"];
    ffe [label="fact_fault_episode\\n{c('fact_fault_episode')}"]; fde [label="fact_detector_eval\\n{c('fact_detector_eval')}"];
    ffc [label="fact_forecast_eval\\n{c('fact_forecast_eval')}"]; }}
  mart [label="mart_* view\\nKPI định nghĩa 1 lần"]; app [label="Dashboard 8 trang" fillcolor="#0e3d7e"];
  csv -> samples; xlsx -> cond; cond -> dims; toml -> dims; samples -> fs; samples -> fq; samples -> fcov;
  samples -> eng; toml -> eng; eng -> fms; eng -> fae; eng -> ffe; eng -> fde; eng -> ffc;
  dims -> mart; fms -> mart; fae -> mart; ffe -> mart; fde -> mart; mart -> app; live -> eng [style=dashed label=" trực tiếp" fontcolor="{ink2}" fontsize=9];
  eng -> app [style=dashed];
}}""", width="stretch")

st.markdown('<div class="pm-q">Bảng trong kho, theo nhóm</div>', unsafe_allow_html=True)
for group in ("Dimension", "Fact", "Mart (view)", "Staging"):
    g = counts[counts.group == group].reset_index()
    with st.expander(f"{group} · {len(g)} bảng · {th.count(g.rows.sum())} dòng", expanded=group == "Dimension",
                     icon=":material/table_chart:"):
        st.dataframe(g[["table", "grain", "rows", "unknown_rows"]], hide_index=True, width="stretch",
                     column_config={"table": "Bảng", "grain": "Grain (1 dòng =)",
                                    "rows": st.column_config.NumberColumn("Số dòng", format="localized"),
                                    "unknown_rows": st.column_config.NumberColumn(
                                        "Dòng 'Không xác định'", help="Dòng −1 theo Kimball tr. 42")})

st.markdown('<div class="pm-q">Bus matrix — quy trình × dimension dùng chung</div>', unsafe_allow_html=True)
bus = [
    ("Đo cảm biến", "fact_sample", "✔", "✔", "✔", "", "✔", ""),
    ("Tổng hợp theo giây", "fact_motor_second", "✔", "✔", "✔", "", "", ""),
    ("Phát báo động", "fact_alert_event", "✔", "✔", "✔", "✔", "", ""),
    ("Sự cố đã ghi nhận", "fact_fault_episode", "✔", "✔", "✔", "✔", "", ""),
    ("Quét ngưỡng", "fact_detector_eval", "✔", "✔", "", "✔", "", ""),
    ("Đánh giá dự báo", "fact_forecast_eval", "✔", "✔", "", "", "", ""),
    ("Lỗi chất lượng", "fact_quality_event", "✔", "✔", "✔", "", "", "✔"),
    ("Độ phủ tệp", "fact_coverage", "✔", "✔", "✔", "", "", ""),
]
st.dataframe([dict(zip(["Quy trình", "Fact", "Phiên", "Động cơ", "Ngày", "Cấu hình", "Hồ sơ mẫu", "Luật CL"], r))
              for r in bus], hide_index=True, width="stretch")
st.code("python -c \"from src.ingestion.warehouse import build_warehouse; build_warehouse()\"   # ~11 s",
        language="powershell")
cache.footer()
