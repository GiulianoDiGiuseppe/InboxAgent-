"""Gmail client with OAuth2 and automatic token refresh."""
import base64
import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


def _get_credentials() -> Credentials:
    creds_path  = os.getenv("GMAIL_CREDENTIALS_PATH", "/secrets/credentials.json")
    token_path  = os.getenv("GMAIL_TOKEN_PATH",       "/secrets/token.json")

    creds = None
    if Path(token_path).exists():
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
            creds = flow.run_local_server(port=0)
        try:
            Path(token_path).parent.mkdir(parents=True, exist_ok=True)
            Path(token_path).write_text(creds.to_json())
        except OSError:
            pass  # volume read-only (pipeline container) — credentials still valid in memory

    return creds


def get_service():
    return build("gmail", "v1", credentials=_get_credentials())


# ── Fetch messaggi ──────────────────────────────────────────────────────────

def get_history(service, history_id: str, user_id: str = "me") -> tuple[list[dict], str | None]:
    """Returns (history_records, current_historyId).
    current_historyId is None when historyId has expired (404)."""
    try:
        all_history: list[dict] = []
        page_token = None
        current_id = None
        while True:
            req = service.users().history().list(
                userId=user_id,
                startHistoryId=history_id,
                historyTypes=["messageAdded"],
                **({"pageToken": page_token} if page_token else {}),
            )
            resp = req.execute()
            current_id = resp.get("historyId", current_id)
            all_history.extend(resp.get("history", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return all_history, current_id
    except HttpError as e:
        if e.resp.status == 404:
            return [], None
        raise


def get_message(service, message_id: str, user_id: str = "me") -> dict:
    return service.users().messages().get(
        userId=user_id, id=message_id, format="full"
    ).execute()


def get_attachment(service, message_id: str, attachment_id: str, user_id: str = "me") -> bytes:
    resp = service.users().messages().attachments().get(
        userId=user_id, messageId=message_id, id=attachment_id
    ).execute()
    return base64.urlsafe_b64decode(resp["data"] + "==")


def get_start_history_id(service, user_id: str = "me") -> str:
    """Fetches the current historyId for the first run."""
    profile = service.users().getProfile(userId=user_id).execute()
    return profile["historyId"]


def list_messages(service, query: str = "is:unread", max_results: int = 10, user_id: str = "me") -> list[dict]:
    resp = service.users().messages().list(
        userId=user_id, q=query, maxResults=max_results
    ).execute()
    return resp.get("messages", [])


# ── Label helpers ───────────────────────────────────────────────────────────

def add_label(service, message_id: str, label_name: str, user_id: str = "me") -> None:
    """Creates the label if it does not exist, then applies it to the message."""
    label_id = _get_or_create_label(service, label_name, user_id)
    service.users().messages().modify(
        userId=user_id,
        id=message_id,
        body={"addLabelIds": [label_id]},
    ).execute()


def _get_or_create_label(service, name: str, user_id: str = "me") -> str:
    labels = service.users().labels().list(userId=user_id).execute().get("labels", [])
    for label in labels:
        if label["name"] == name:
            return label["id"]
    new_label = service.users().labels().create(
        userId=user_id,
        body={"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"},
    ).execute()
    return new_label["id"]


# ── Send helpers ────────────────────────────────────────────────────────────

def send_reply(
    service,
    thread_id: str,
    message_id: str,
    to: str,
    subject: str,
    body: str,
    user_id: str = "me",
) -> dict:
    """Sends a reply in an existing thread via the Gmail API."""
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    msg["In-Reply-To"] = message_id
    msg["References"] = message_id
    msg.set_content(body)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return service.users().messages().send(
        userId=user_id,
        body={"raw": raw, "threadId": thread_id},
    ).execute()


# ── Parse helpers ───────────────────────────────────────────────────────────

def parse_headers(payload: dict) -> dict[str, str]:
    headers = {}
    for h in payload.get("headers", []):
        headers[h["name"].lower()] = h["value"]
    return headers


def decode_body(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
    except Exception:
        return ""


def extract_body(payload: dict) -> tuple[str, str | None]:
    """Returns (plain_text, html_text)."""
    plain, html = "", None

    mime = payload.get("mimeType", "")
    if mime == "text/plain":
        plain = decode_body(payload.get("body", {}).get("data", ""))
    elif mime == "text/html":
        html = decode_body(payload.get("body", {}).get("data", ""))
    elif mime.startswith("multipart/"):
        for part in payload.get("parts", []):
            p, h = extract_body(part)
            plain = plain or p
            html  = html  or h

    return plain, html
