import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
from utils import get_redis

r = get_redis()

PRESETS = [
    {
        "label": "📅 Meeting request",
        "from_name": "Marco Rossi",
        "from_email": "marco.rossi@company.com",
        "subject": "Q3 project meeting",
        "body": "Hi,\n\nI'd like to schedule a call on Friday June 20 at 10:00 AM to align on the Q3 project. Can you join?\n\nMarco",
        "event_type": "new_thread",
    },
    {
        "label": "📋 Task assignment",
        "from_name": "Sara Conti",
        "from_email": "sara.conti@company.com",
        "subject": "Document review by Friday",
        "body": "Hi,\n\nPlease review the attached document and send me your feedback by Friday June 14. This is high priority.\n\nThanks,\nSara",
        "event_type": "new_thread",
    },
    {
        "label": "ℹ️ FYI newsletter",
        "from_name": "Newsletter Team",
        "from_email": "newsletter@updates.com",
        "subject": "Monthly updates — June 2026",
        "body": "Hi,\n\nHere are the updates for June 2026. No action required on your part.\n\nEnjoy the read!",
        "event_type": "new_thread",
    },
    {
        "label": "🚨 Suspicious email",
        "from_name": "Support Team",
        "from_email": "noreply@bank-secure-alert.xyz",
        "subject": "URGENT: Verify your account",
        "body": "Your account has been compromised. Click here immediately to verify your credentials: http://malicious-link.xyz/login",
        "event_type": "new_thread",
    },
]

st.header("🧪 Test Email Simulator")
st.caption(
    "Inject a fake email directly into the pipeline (bypasses Gmail). "
    "The agent will process it and you will find it in the **Approvals** page."
)

# ── Preset buttons ────────────────────────────────────────────────────────────
st.subheader("📋 Predefined scenarios")
st.caption("Click to pre-fill the form.")
cols = st.columns(len(PRESETS))
for i, preset in enumerate(PRESETS):
    with cols[i]:
        if st.button(preset["label"], key=f"preset_{i}"):
            st.session_state["preset_from_name"]  = preset["from_name"]
            st.session_state["preset_from_email"] = preset["from_email"]
            st.session_state["preset_subject"]    = preset["subject"]
            st.session_state["preset_body"]       = preset["body"]
            st.session_state["preset_event_type"] = preset["event_type"]

st.divider()

# ── Injection form ────────────────────────────────────────────────────────────
with st.form("test_email_form"):
    col1, col2 = st.columns(2)

    with col1:
        from_name        = st.text_input("Sender name",  value=st.session_state.get("preset_from_name",  "Luca Bianchi"))
        from_email_input = st.text_input("Sender email", value=st.session_state.get("preset_from_email", "luca.bianchi@example.com"))
        subject          = st.text_input("Subject",      value=st.session_state.get("preset_subject",    "Meeting request"))
        event_type_opts  = ["new_thread", "thread_reply", "new_message"]
        preset_et        = st.session_state.get("preset_event_type", "new_thread")
        event_type = st.selectbox(
            "Event type",
            event_type_opts,
            index=event_type_opts.index(preset_et) if preset_et in event_type_opts else 0,
            help="new_thread = first email of the thread",
        )

    with col2:
        default_body = (
            "Hi,\n\nI'm writing to schedule a meeting next Tuesday at 3:00 PM "
            "to discuss the AgentMail project.\n\nLet me know if you are available.\n\nThanks,\nLuca"
        )
        body             = st.text_area("Email body", value=st.session_state.get("preset_body", default_body), height=200)
        thread_id_input  = st.text_input("Thread ID (leave blank to auto-generate)",  value="")
        message_id_input = st.text_input("Message ID (leave blank to auto-generate)", value="")

    submitted = st.form_submit_button("🚀 Send to pipeline", type="primary")

if submitted:
    if not subject or not body or not from_email_input:
        st.error("Please fill in at least: sender, subject and body.")
    else:
        try:
            from schemas.event_schema import EmailEvent, EmailAddress

            msg_id    = message_id_input.strip() or f"test-{uuid.uuid4().hex[:8]}"
            thread_id = thread_id_input.strip()  or f"thread-{uuid.uuid4().hex[:8]}"

            event = EmailEvent.model_validate({
                "event_type":  event_type,
                "message_id":  msg_id,
                "thread_id":   thread_id,
                "received_at": datetime.now(timezone.utc).isoformat(),
                "subject":     subject,
                "snippet":     body[:100],
                "from":        {"name": from_name, "email": from_email_input},
                "body_plain":  body,
            })

            data = json.loads(event.model_dump_json(by_alias=True))
            payload = {k: json.dumps(v) if isinstance(v, (dict, list)) else str(v) for k, v in data.items()}

            redis_id = r.xadd("email:inbox", payload)

            st.success("Email injected successfully!")
            st.code(f"Redis Stream ID : {redis_id}\nMessage ID     : {msg_id}\nThread ID      : {thread_id}")
            st.info("Go to **Approvals** and press **Refresh** in a few seconds to see the draft.")

        except Exception as e:
            st.error(f"Error during injection: {e}")
            st.exception(e)
