import json
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
from utils import get_redis

r = get_redis()

st.header("🧠 Reasoning Dashboard")
st.caption("Shows the agent's reasoning for each processed email.")

if st.button("🔄 Refresh"):
    st.rerun()

all_keys = r.keys("approval:*")

if not all_keys:
    st.info("No data available. Process at least one email to see the reasoning.")
else:
    for key in sorted(all_keys, reverse=True)[:10]:
        data = r.hgetall(key)
        try:
            payload = json.loads(data.get("interrupt_payload", "{}"))
        except Exception:
            continue

        if not payload:
            continue

        subject    = payload.get("subject",    "N/A")
        from_email = payload.get("from_email", "N/A")
        status     = data.get("status", "unknown")
        status_icon = {"pending": "⏳", "approved": "✅", "rejected": "❌"}.get(status, "❓")

        with st.expander(f"{status_icon} {subject} | {from_email}", expanded=False):
            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Classification")
                analysis_data = payload.get("analysis", {})
                if isinstance(analysis_data, dict):
                    st.json({
                        "intent":     analysis_data.get("intent", "N/A"),
                        "risk_level": analysis_data.get("risk_level", "none"),
                        "summary":    analysis_data.get("summary", ""),
                        "reasoning":  analysis_data.get("reasoning", ""),
                    })
                else:
                    st.write(f"Intent: {payload.get('intent', 'N/A')}")
                    st.write(f"Summary: {payload.get('summary', '')}")

                st.subheader("RAG Retrieved")
                st.write(f"📧 Sent emails: **{len(payload.get('rag_sent_emails', []))}** docs")
                st.write(f"🔗 Resolved threads: **{len(payload.get('rag_threads', []))}** docs")
                st.write(f"💡 Facts: **{len(payload.get('rag_facts', []))}** docs")

                for doc in payload.get("rag_sent_emails", [])[:2]:
                    with st.container():
                        st.caption(f"📤 Sent to: {doc.get('metadata', {}).get('to', '')}")
                        st.text(doc.get("document", "")[:200])

            with col2:
                st.subheader("Generated draft")
                st.text_area(
                    "Draft:",
                    value=payload.get("draft", ""),
                    height=200,
                    disabled=True,
                    key=f"rd_draft_{key}",
                )

                langsmith_project = os.getenv("LANGCHAIN_PROJECT", "agentmail")
                st.markdown(
                    f"🔗 [Open LangSmith trace](https://smith.langchain.com/projects/{langsmith_project})",
                    unsafe_allow_html=False,
                )

                st.subheader("Graph State")
                with st.expander("View full JSON state"):
                    st.json(payload)
