"""
Load the Enron email dataset into AgentMail's pipeline.

Raw CSV schema (Kaggle wcukierski/enron-email-dataset):
    file      — mailbox path, e.g. "allen-p/_sent_mail/1."
    message   — full RFC 2822 email text

After parsing, produces the schema from Kaggle notebook zichen/explore-enron:
    Date          datetime64[ns]
    From                  object
    To                    object
    Subject               object
    X-From                object
    X-To                  object
    X-cc                  object
    X-bcc                 object
    X-Folder              object
    X-Origin              object
    X-FileName            object
    content               object
    user                  object

Storage targets:
    --publish   Redis Stream  email:inbox         (pipeline input)
    --chroma    ChromaDB      sent_emails          (sent emails for RAG style)
                ChromaDB      resolved_threads     (paired received+sent for precedent RAG)
                ChromaDB      facts                (one fact per unique contact)
    --postgres  PostgreSQL    contacts             (email -> display name)

Usage:
    python scripts/load_enron.py [options]

    --csv       Path to emails.csv        (default: data/enron/emails.csv)
    --limit     Max rows to process       (default: 1000; 0 = all ~517k rows)
    --publish   Publish events to Redis Stream email:inbox
    --chroma    Seed all ChromaDB collections
    --postgres  Seed PostgreSQL contacts table
"""
import argparse
import email as _email
import email.header as _email_header
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

root = Path(__file__).parent.parent
sys.path.insert(0, str(root / "shared"))
sys.path.insert(0, str(root / "pipeline"))

from dotenv import load_dotenv
load_dotenv(root / ".env", override=True)

from schemas.event_schema import EmailEvent, EmailAddress


# ── Encoding helpers ─────────────────────────────────────────────────────────

# Enron emails declare various charsets; try them in this order before giving up
_ENCODING_FALLBACKS = ("utf-8", "latin-1", "iso-8859-1", "ascii", "cp1252")


def _decode_bytes(data: bytes, charset: str | None) -> str:
    """Decode bytes using the declared charset, falling back gracefully."""
    candidates = [charset] if charset else []
    candidates += [e for e in _ENCODING_FALLBACKS if e != charset]
    for enc in candidates:
        if not enc:
            continue
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("latin-1", errors="replace")


def _decode_header_value(value: str | None) -> str | None:
    """Decode an RFC 2047 encoded header value, e.g. '=?utf-8?q?...?='."""
    if not value:
        return None
    try:
        parts = []
        for chunk, charset in _email_header.decode_header(value):
            if isinstance(chunk, bytes):
                parts.append(_decode_bytes(chunk, charset))
            else:
                parts.append(chunk)
        return "".join(parts)
    except Exception:
        return value


def _extract_body(msg: _email.message.Message) -> str:
    """Extract plain-text body, handling multipart, CTE (base64/QP), and charsets."""
    if msg.is_multipart():
        parts: list[str] = []
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                charset = part.get_content_charset()
                raw_bytes = part.get_payload(decode=True)  # applies CTE decoding
                if raw_bytes is not None:
                    parts.append(_decode_bytes(raw_bytes, charset))
        return "\n".join(parts)
    else:
        charset = msg.get_content_charset()
        raw_bytes = msg.get_payload(decode=True)  # applies CTE decoding
        if raw_bytes is not None:
            return _decode_bytes(raw_bytes, charset)
        # Fallback: get_payload(decode=True) returns None for non-encoded text parts
        return str(msg.get_payload() or "")


# ── CSV parsing ──────────────────────────────────────────────────────────────

def _parse_raw_message(raw: str) -> dict:
    """Parse one RFC 2822 message string into a flat dict of headers + content."""
    if not raw or not isinstance(raw, str):
        return {k: None for k in ("Date", "From", "To", "Subject",
                                   "X-From", "X-To", "X-cc", "X-bcc",
                                   "X-Folder", "X-Origin", "X-FileName", "content")}
    msg = _email.message_from_string(raw)

    return {
        "Date":       msg.get("Date"),
        "From":       _decode_header_value(msg.get("From")),
        "To":         _decode_header_value(msg.get("To")),
        "Subject":    _decode_header_value(msg.get("Subject")) or "(no subject)",
        "X-From":     _decode_header_value(msg.get("X-From")),
        "X-To":       _decode_header_value(msg.get("X-To")),
        "X-cc":       _decode_header_value(msg.get("X-cc")),
        "X-bcc":      _decode_header_value(msg.get("X-bcc")),
        "X-Folder":   _decode_header_value(msg.get("X-Folder")),
        "X-Origin":   _decode_header_value(msg.get("X-Origin")),
        "X-FileName": _decode_header_value(msg.get("X-FileName")),
        "content":    _extract_body(msg).strip(),
    }


def load_and_parse(csv_path: Path, limit: int = 1000) -> pd.DataFrame:
    """Load the raw CSV and return a fully-parsed DataFrame with the Enron schema."""
    print(f"Reading {csv_path} ...")
    raw_df = pd.read_csv(
        csv_path,
        nrows=limit if limit > 0 else None,
        encoding="utf-8",
        on_bad_lines="skip",  # skip any malformed CSV rows
    )
    print(f"  Raw rows loaded: {len(raw_df):,}")

    # Extract 'user' from file path  e.g. "allen-p/_sent_mail/1." -> "allen-p"
    raw_df["user"] = raw_df["file"].str.split("/").str[0]

    print("  Parsing RFC 2822 messages...")
    parsed = raw_df["message"].apply(_parse_raw_message)
    parsed_df = pd.DataFrame(list(parsed))
    parsed_df["user"] = raw_df["user"].values

    # Coerce Date to datetime
    parsed_df["Date"] = pd.to_datetime(parsed_df["Date"], utc=True, errors="coerce", format="mixed")

    # Enforce column order matching the reference schema
    cols = ["Date", "From", "To", "Subject",
            "X-From", "X-To", "X-cc", "X-bcc",
            "X-Folder", "X-Origin", "X-FileName",
            "content", "user"]
    parsed_df = parsed_df[cols]

    print(f"  Parsed schema:")
    print(f"  {parsed_df.dtypes.to_string()}")
    print(f"  Non-null counts: Date={parsed_df['Date'].notna().sum()}, "
          f"From={parsed_df['From'].notna().sum()}, content={parsed_df['content'].notna().sum()}")

    return parsed_df


# ── Row -> EmailEvent ──────────────────────────────────────────────────────────

def _addr(raw: str | None) -> EmailAddress:
    """'Name <email>' or plain email -> EmailAddress."""
    if not raw or not isinstance(raw, str):
        return EmailAddress(email="unknown@enron.com")
    raw = raw.strip()
    if "<" in raw:
        name, email = raw.split("<", 1)
        return EmailAddress(name=name.strip().strip('"') or None, email=email.rstrip(">").strip())
    if "@" in raw:
        return EmailAddress(email=raw)
    return EmailAddress(email="unknown@enron.com")


def _addr_list(raw: str | None) -> list[EmailAddress]:
    if not raw or not isinstance(raw, str):
        return []
    return [_addr(a) for a in raw.split(",") if a.strip()]


def row_to_event(row: pd.Series) -> EmailEvent:
    """Convert one parsed Enron row into an EmailEvent."""
    message_id = str(uuid.uuid4())
    # Use X-Folder as thread proxy — emails in the same folder share a thread bucket
    thread_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, str(row.get("X-Folder") or message_id)))

    from_addr   = _addr(row.get("From"))
    to_list     = _addr_list(row.get("To"))
    cc_list     = _addr_list(row.get("X-cc"))

    date_val = row.get("Date")
    try:
        if pd.isna(date_val):
            received_at = datetime.now(timezone.utc)
        elif isinstance(date_val, datetime):
            received_at = date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        else:
            received_at = datetime.now(timezone.utc)
    except (TypeError, ValueError):
        received_at = datetime.now(timezone.utc)

    content = str(row.get("content") or "")

    def _str(v) -> str | None:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return None
        s = str(v).strip()
        return s if s else None

    return EmailEvent(
        event_type="new_message",
        message_id=message_id,
        thread_id=thread_id,
        received_at=received_at,
        subject=_str(row.get("Subject")) or "(no subject)",
        snippet=content[:150].replace("\n", " "),
        **{"from": from_addr},
        to=to_list,
        cc=cc_list,
        body_plain=content,
        is_first_message=True,
        message_count=1,
        participants=[from_addr] + to_list + cc_list,
        x_from=_str(row.get("X-From")),
        x_to=_str(row.get("X-To")),
        x_cc=_str(row.get("X-cc")),
        x_bcc=_str(row.get("X-bcc")),
        x_folder=_str(row.get("X-Folder")),
        x_origin=_str(row.get("X-Origin")),
        x_filename=_str(row.get("X-FileName")),
        user=_str(row.get("user")),
    )


# ── Loaders ──────────────────────────────────────────────────────────────────

def publish_to_redis(events: list[EmailEvent]) -> None:
    import redis as _redis
    from publisher import publish
    r = _redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379"), decode_responses=True
    )
    for evt in events:
        publish(r, evt)
    print(f"  Published {len(events):,} events -> Redis Stream email:inbox")


def _is_sent(file_path: str) -> bool:
    """Return True if the Enron file path or X-Folder indicates a Sent folder."""
    p = (file_path or "").lower()
    return any(tok in p for tok in ("_sent_mail", "sent_items", "sent mail", "/sent/", "sent items"))


def seed_received_emails(df: pd.DataFrame, limit: int = 500) -> None:
    """Populate received_emails ChromaDB collection from the Enron DataFrame.

    All emails are treated as received (inbox context for the pipeline).
    summary = first 300 chars of body; intent/risk_level default to 'unknown'/'low'.
    """
    from memory.chroma_init import get_collection  # type: ignore[import]
    from tqdm import tqdm

    clean = df.dropna(subset=["From", "content"])
    clean = clean[~clean["X-Folder"].fillna("").apply(_is_sent)]
    sample = clean.head(limit)

    col = get_collection("received_emails")
    ok = 0
    errors = 0
    for _, row in tqdm(sample.iterrows(), total=len(sample), desc="received_emails", unit="doc"):
        try:
            from_email = str(row.get("From") or "unknown@enron.com")
            subject    = str(row.get("Subject") or "(no subject)")
            body       = str(row.get("content", ""))
            date_val   = row.get("Date")
            received_at = date_val.isoformat() if pd.notna(date_val) else datetime.now(timezone.utc).isoformat()
            folder      = str(row.get("X-Folder") or "")
            summary     = body[:300].replace("\n", " ")
            message_id  = str(uuid.uuid5(
                uuid.NAMESPACE_DNS,
                f"recv:{from_email}:{subject}:{body[:80]}",
            ))
            thread_id   = str(uuid.uuid5(uuid.NAMESPACE_DNS, folder or message_id))
            doc = f"{subject}\n{summary}"
            col.upsert(
                documents=[doc],
                ids=[message_id],
                metadatas=[{
                    "message_id":  message_id,
                    "thread_id":   thread_id,
                    "from_email":  from_email,
                    "subject":     subject,
                    "summary":     summary,
                    "intent":      "unknown",
                    "risk_level":  "low",
                    "labels":      "[]",
                    "received_at": received_at,
                    "has_reply":   "false",
                }],
            )
            ok += 1
        except Exception as e:
            errors += 1
            if errors == 1:
                tqdm.write(f"  received_emails warning: {e}")
    print(f"  ChromaDB received_emails  -> {ok:,} documents ({errors} errors)")


def seed_chroma(df: pd.DataFrame, limit: int = 500, reset: bool = False) -> None:
    """Populate all four ChromaDB collections from the Enron DataFrame.

    sent_emails      — emails from Sent folders (RAG style matching)
    resolved_threads — paired received+sent within the same X-Folder thread bucket
    facts            — one fact entry per unique contact (display name from X-From)
    """
    from memory.chroma_init import reset_collections  # type: ignore[import]
    from memory.long_term import (
        add_sent_email, add_resolved_thread, add_fact,
    )
    from tqdm import tqdm

    if reset:
        print("  Resetting ChromaDB collections...")
        reset_collections()

    clean = df.dropna(subset=["From", "content"])
    sample = clean.head(limit)

    # ── sent_emails ───────────────────────────────────────────────────────────
    # Use X-Folder (e.g. "\Allen, Phillip\Sent Items") for sent detection;
    # 'user' is only the mailbox owner name and never contains "sent".
    sent_df = sample[sample["X-Folder"].apply(
        lambda f: _is_sent(str(f)) if pd.notna(f) else False
    )]
    if len(sent_df) == 0:
        sent_df = sample

    ok_sent = 0
    errors_sent = 0
    for _, row in tqdm(sent_df.iterrows(), total=len(sent_df), desc="sent_emails", unit="doc"):
        try:
            date_val = row.get("Date")
            sent_at = date_val.isoformat() if pd.notna(date_val) else None
            to_raw = str(row.get("To") or "unknown@enron.com")
            to_email = to_raw.split(",")[0].strip()
            body = str(row.get("content", ""))[:1000]
            subject = str(row.get("Subject") or "(no subject)")
            from_email = str(row.get("From") or "unknown@enron.com")
            message_id = str(uuid.uuid5(
                uuid.NAMESPACE_DNS,
                f"sent:{from_email}:{to_email}:{subject}:{body[:80]}",
            ))
            add_sent_email(
                message_id=message_id,
                body=body,
                to_email=to_email,
                subject=subject,
                sent_at=sent_at,
            )
            ok_sent += 1
        except Exception as e:
            errors_sent += 1
            if errors_sent == 1:
                tqdm.write(f"  sent_emails warning: {e}")
    print(f"  ChromaDB sent_emails      -> {ok_sent:,} documents ({errors_sent} errors)")

    # ── resolved_threads ──────────────────────────────────────────────────────
    ok_threads = 0
    errors_threads = 0
    grouped = list(sample.groupby("X-Folder", dropna=True))
    for folder, group in tqdm(grouped, desc="resolved_threads", unit="thread"):
        if len(group) < 2:
            continue
        rows = list(group.itertuples(index=False))
        received_row = rows[0]
        sent_row = rows[-1]
        try:
            thread_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, str(folder)))
            add_resolved_thread(
                thread_id=thread_id,
                received_body=str(getattr(received_row, "content", "") or "")[:800],
                sent_body=str(getattr(sent_row, "content", "") or "")[:800],
                from_email=str(getattr(received_row, "From", "") or ""),
                subject=str(getattr(received_row, "Subject", "(no subject)") or "(no subject)"),
            )
            ok_threads += 1
        except Exception as e:
            errors_threads += 1
            if errors_threads == 1:
                tqdm.write(f"  resolved_threads warning: {e}")
    print(f"  ChromaDB resolved_threads -> {ok_threads:,} documents ({errors_threads} errors)")

    # ── facts ─────────────────────────────────────────────────────────────────
    seen_emails: set[str] = set()
    ok_facts = 0
    errors_facts = 0
    for _, row in tqdm(sample.iterrows(), total=len(sample), desc="facts", unit="contact"):
        from_email = str(row.get("From") or "").strip()
        x_from = str(row.get("X-From") or "").strip()
        x_origin = str(row.get("X-Origin") or "").strip()
        if not from_email or from_email in seen_emails or not x_from:
            continue
        seen_emails.add(from_email)
        fact = f"{x_from} ({from_email})"
        if x_origin:
            fact += f", mailbox origin: {x_origin}"
        try:
            add_fact(
                fact=fact,
                contact_email=from_email,
                fact_type="profile",
                source_message_id="",
            )
            ok_facts += 1
        except Exception as e:
            errors_facts += 1
            if errors_facts == 1:
                tqdm.write(f"  facts warning: {e}")
    print(f"  ChromaDB facts            -> {ok_facts:,} documents ({errors_facts} errors)")


def seed_postgres(df: pd.DataFrame, limit: int = 2000) -> None:
    """Upsert unique Enron senders into the PostgreSQL contacts table."""
    from memory.db_init import init_db
    from memory.audit import upsert_contact
    from tqdm import tqdm

    init_db()

    sample = df.dropna(subset=["From"]).head(limit)
    seen: set[str] = set()
    ok = 0
    errors = 0
    for _, row in tqdm(sample.iterrows(), total=len(sample), desc="pg contacts", unit="contact"):
        from_email = str(row.get("From") or "").strip()
        x_from = str(row.get("X-From") or "").strip() or None
        if not from_email or "@" not in from_email or from_email in seen:
            continue
        seen.add(from_email)
        try:
            upsert_contact(email=from_email, name=x_from)
            ok += 1
        except Exception as e:
            errors += 1
            if errors == 1:
                tqdm.write(f"  contacts warning: {e}")
    print(f"  PostgreSQL contacts       -> {ok:,} rows upserted ({errors} errors)")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Load Enron dataset into AgentMail")
    # Prefer the 3k-row sample for fast iteration; fall back to full CSV
    _docker_sample = Path("/data/enron/emails_sample.csv")
    _local_sample  = root / "data" / "enron" / "emails_sample.csv"
    _docker_full   = Path("/data/enron/emails.csv")
    _local_full    = root / "data" / "enron" / "emails.csv"
    _default_csv = str(
        next(p for p in (_docker_sample, _local_sample, _docker_full, _local_full) if p.exists())
    )
    parser.add_argument("--csv",      default=_default_csv,
                        help="Path to Enron emails.csv")
    parser.add_argument("--limit",    type=int, default=300,
                        help="Max rows to parse and load (0 = all ~517k)")
    parser.add_argument("--publish",  action="store_true",
                        help="Publish EmailEvents to Redis Stream email:inbox")
    parser.add_argument("--chroma",   action="store_true",
                        help="Seed ChromaDB sent_emails/resolved_threads/facts (uses --limit rows)")
    parser.add_argument("--received", action="store_true",
                        help="Seed ChromaDB received_emails collection (all rows treated as received)")
    parser.add_argument("--reset",    action="store_true",
                        help="Drop and recreate ChromaDB collections before seeding (fixes embedding conflicts)")
    parser.add_argument("--postgres", action="store_true",
                        help="Seed PostgreSQL contacts (uses --limit rows)")
    args = parser.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.exists():
        print(f"ERROR: CSV not found at {csv_path}")
        print("  Download first:")
        print("  kaggle datasets download -d wcukierski/enron-email-dataset -p data/enron --unzip")
        sys.exit(1)

    df = load_and_parse(csv_path, args.limit)

    events: list[EmailEvent] = []
    errors = 0
    for _, row in df.iterrows():
        try:
            events.append(row_to_event(row))
        except Exception as e:
            errors += 1
            if errors <= 5:
                print(f"  Warning: row skipped — {e}")

    print(f"\nConverted {len(events):,} rows -> EmailEvent ({errors} skipped)")

    if args.publish:
        publish_to_redis(events)

    if args.chroma:
        chroma_limit = args.limit if args.limit > 0 else len(df)
        print(f"\nSeeding ChromaDB sent collections ({chroma_limit:,} rows)...")
        seed_chroma(df, limit=chroma_limit, reset=args.reset)

    if args.received:
        recv_limit = args.limit if args.limit > 0 else len(df)
        print(f"\nSeeding ChromaDB received_emails ({recv_limit:,} rows)...")
        seed_received_emails(df, limit=recv_limit)

    if args.postgres:
        postgres_limit = args.limit if args.limit > 0 else len(df)
        print(f"\nSeeding PostgreSQL contacts ({postgres_limit:,} rows)...")
        seed_postgres(df, limit=postgres_limit)

    if not any([args.publish, args.chroma, args.received, args.postgres]):
        print("\nDry run. Use --publish / --chroma / --postgres to write data.")
        if events:
            import json
            sample = events[0].model_dump(mode="json", by_alias=True)
            print("\nSample EmailEvent (first row):")
            print(json.dumps(sample, indent=2, default=str)[:1000] + "\n  ...")


if __name__ == "__main__":
    main()
