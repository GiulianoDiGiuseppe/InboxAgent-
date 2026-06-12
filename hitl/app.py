"""AgentMail HITL — entry point."""
import streamlit as st

st.set_page_config(
    page_title="AgentMail HITL",
    page_icon="✉️",
    layout="wide",
)

pg = st.navigation([
    st.Page("pages/approvals.py",  title="Approvals",   icon="✉️"),
    st.Page("pages/reasoning.py",  title="Reasoning",   icon="🧠"),
    st.Page("pages/tasks.py",      title="Tasks",       icon="✅"),
    st.Page("pages/history.py",    title="History",     icon="📜"),
    st.Page("pages/calendar.py",   title="Calendar",    icon="📅"),
    st.Page("pages/db_browser.py",     title="DB Browser",  icon="🗄️"),
    st.Page("pages/chroma_browser.py", title="ChromaDB",    icon="🔮"),
    st.Page("pages/test_email.py",     title="Test Email",  icon="🧪"),
])

pg.run()
