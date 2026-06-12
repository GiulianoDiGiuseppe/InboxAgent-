"""Anthropic-SDK tool specs for PostgreSQL database operations."""

READ_DB_TOOLS = [
    {
        "name": "get_open_tasks",
        "description": (
            "Retrieve all currently open tasks ordered by priority and deadline. "
            "Useful for understanding pending workload when drafting a reply."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_upcoming_events",
        "description": (
            "Retrieve upcoming scheduled calendar events. "
            "Useful to check availability or reference known meetings."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Max events to return (default 5)"},
            },
            "required": [],
        },
    },
    {
        "name": "get_contact_info",
        "description": (
            "Look up a contact's stored profile: name, known facts, last interaction date. "
            "Use this to personalize a reply or check if they are a known contact."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "email": {"type": "string", "description": "Contact email address"},
            },
            "required": ["email"],
        },
    },
]

WRITE_DB_TOOLS = [
    {
        "name": "create_task",
        "description": (
            "Create a new task in the task manager from this email. "
            "Use when the email clearly assigns work that must be tracked."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title":            {"type": "string", "description": "Short task title"},
                "priority":         {"type": "string", "enum": ["high", "medium", "low"]},
                "deadline":         {"type": "string", "description": "ISO8601 date or plain text (optional)"},
                "email_message_id": {"type": "string", "description": "Source email message ID (optional)"},
            },
            "required": ["title"],
        },
    },
    {
        "name": "upsert_contact",
        "description": "Add or update a contact record in the database.",
        "input_schema": {
            "type": "object",
            "properties": {
                "email": {"type": "string", "description": "Contact email address"},
                "name":  {"type": "string", "description": "Display name (optional)"},
            },
            "required": ["email"],
        },
    },
]
