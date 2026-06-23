"""
HomeAdvantage — combined entry point.

Tab 1 (WS1): Document Field Extractor
Tab 2 (WS2): MLS Property Search Assistant

Shared elements (page config, CSS, logo header) live here.
Each workstream's UI is in its own module under workstreams/.
"""

import base64

import streamlit as st

# ── Page config — must be the very first Streamlit call ──────────────────────
st.set_page_config(
    page_title="HomeAdvantage",
    page_icon="logo.png",
    layout="wide",
)

# ── Shared CSS and branding ───────────────────────────────────────────────────
with open("style.css") as _css:
    st.markdown(f"<style>{_css.read()}</style>", unsafe_allow_html=True)

with open("logo.png", "rb") as _f:
    _logo_b64 = base64.b64encode(_f.read()).decode()

st.markdown(
    f"""
    <div style='text-align: center; padding: 10px 0 5px 0;'>
        <img src='data:image/png;base64,{_logo_b64}' width='400'>
        <h1>HomeAdvantage</h1>
    </div>
    """,
    unsafe_allow_html=True,
)

# ── Top-level workstream tabs ─────────────────────────────────────────────────
tab_ws1, tab_ws2 = st.tabs(["📄 Document Field Extractor", "🏡 Property Search"])

with tab_ws1:
    from workstreams import ws1_document_extractor
    ws1_document_extractor.render()

with tab_ws2:
    from workstreams import ws2_property_search
    ws2_property_search.render()
