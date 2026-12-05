"""Dashboard giám sát nhiệt động cơ robot – điểm vào và điều hướng.

    streamlit run app.py
"""

import streamlit as st

st.set_page_config(page_title="Robot PdM", page_icon="🤖", layout="wide")
st.navigation({
    "Vận hành": [
        st.Page("pages/0_Tong_quan.py", title="Tổng quan", icon="🏠", default=True),
        st.Page("pages/1_Giam_sat_phien.py", title="Giám sát phiên", icon="📈"),
        st.Page("pages/4_Phien_test.py", title="Phiên test (chưa nhãn)", icon="🧭"),
    ],
    "Phân tích": [
        st.Page("pages/2_Danh_gia_canh_bao.py", title="Đánh giá cảnh báo", icon="🎯"),
        st.Page("pages/3_Chat_luong_du_lieu.py", title="Chất lượng dữ liệu", icon="🧪"),
    ],
}).run()
