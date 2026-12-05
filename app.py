"""Dashboard cảnh báo sớm quá nhiệt động cơ robot — điểm vào và điều hướng.

    streamlit run app.py

9 trang chia 3 nhóm (định luật Hick, chunking): Vận hành (trực tiếp, mỗi giây) →
Phân tích (lịch sử) → Dữ liệu. Xem docs/dashboard_v3_canh_bao_som.md.
"""

import streamlit as st

from src.dashboard import cache

st.set_page_config(page_title="Cảnh báo sớm nhiệt động cơ", page_icon=":material/device_thermostat:",
                   layout="wide", initial_sidebar_state="expanded")
nav = st.navigation({
    "Vận hành · trực tiếp": [
        st.Page("views/1_Trung_tam_canh_bao.py", title="Trung tâm cảnh báo", icon=":material/emergency_home:",
                default=True),
        st.Page("views/9_Dieu_hanh_su_co.py", title="Điều hành sự cố (mô phỏng)", icon=":material/psychology:"),
        st.Page("views/2_Chi_tiet_dong_co.py", title="Chi tiết động cơ", icon=":material/monitor_heart:"),
        st.Page("views/3_Nhat_ky_su_co.py", title="Nhật ký sự cố", icon=":material/receipt_long:"),
    ],
    "Phân tích · lịch sử": [
        st.Page("views/4_Hieu_qua_canh_bao.py", title="Hiệu quả cảnh báo", icon=":material/target:"),
        st.Page("views/5_Xu_the_du_bao.py", title="Xu thế & dự báo", icon=":material/trending_up:"),
        st.Page("views/6_Suc_khoe_dong_co.py", title="Sức khỏe động cơ", icon=":material/precision_manufacturing:"),
    ],
    "Dữ liệu": [
        st.Page("views/7_Chat_luong_du_lieu.py", title="Chất lượng dữ liệu", icon=":material/fact_check:"),
        st.Page("views/8_Kho_pipeline.py", title="Kho & pipeline", icon=":material/account_tree:"),
    ],
})
cache.warm_up()
if cache.DEFAULT_DB_PATH.exists():
    cache.sidebar_controls()
nav.run()
