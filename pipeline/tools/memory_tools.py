"""Anthropic-SDK tool specs for ChromaDB memory operations."""

READ_MEMORY_TOOLS = [
    {
        "name": "search_sent_emails",
        "description": (
            "Search past sent emails for style and tone matching. "
            "Useful to understand how you typically write to a specific person."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query":    {"type": "string", "description": "Semantic search query"},
                "to_email": {"type": "string", "description": "Filter by recipient email (optional)"},
                "n":        {"type": "integer", "description": "Number of results (default 3)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_contact_facts",
        "description": (
            "Retrieve stored facts and preferences about a specific contact: "
            "role, budget, communication style, constraints."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "contact_email": {"type": "string", "description": "Contact email address"},
                "query":         {"type": "string", "description": "Semantic query (optional, defaults to email)"},
                "n":             {"type": "integer", "description": "Number of results (default 5)"},
            },
            "required": ["contact_email"],
        },
    },
    {
        "name": "search_resolved_threads",
        "description": (
            "Search previously resolved email threads for precedents. "
            "Returns full received+reply pairs for similar topics."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Semantic search query"},
                "n":     {"type": "integer", "description": "Number of results (default 3)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_contact_history",
        "description": (
            "Check if a contact is known — i.e., whether you have previously "
            "exchanged emails with them. Returns count and recent subjects."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "email": {"type": "string", "description": "Contact email address"},
            },
            "required": ["email"],
        },
    },
    {
        "name": "search_received_emails",
        "description": (
            "Search incoming emails by topic or sender. "
            "Useful to find prior emails from this person on a similar subject."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query":      {"type": "string", "description": "Semantic search query"},
                "from_email": {"type": "string", "description": "Filter by sender email (optional)"},
                "n":          {"type": "integer", "description": "Number of results (default 5)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_thread_emails",
        "description": (
            "Retrieve all emails in a specific thread by thread_id. "
            "Use this to see the full conversation history."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string", "description": "The thread ID"},
                "n":         {"type": "integer", "description": "Max emails to return (default 20)"},
            },
            "required": ["thread_id"],
        },
    },
]

WRITE_MEMORY_TOOLS = [
    {
        "name": "save_contact_fact",
        "description": (
            "Save a fact or preference about a contact to long-term memory. "
            "Use this when you notice something worth remembering in the email "
            "(e.g. budget, role, preferred reply style)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "contact_email": {"type": "string", "description": "Contact email address"},
                "fact":          {"type": "string", "description": "The fact to save"},
                "fact_type":     {
                    "type": "string",
                    "enum": ["preference", "role", "budget", "constraint", "calendar", "general"],
                    "description": "Category of the fact (default: general)",
                },
            },
            "required": ["contact_email", "fact"],
        },
    },
    {
        "name": "save_completed_task",
        "description": "Save a completed task description to long-term memory for future reference.",
        "input_schema": {
            "type": "object",
            "properties": {
                "description":       {"type": "string", "description": "Task description"},
                "priority":          {"type": "string", "enum": ["high", "medium", "low"]},
                "source_message_id": {"type": "string", "description": "Origin email message ID (optional)"},
            },
            "required": ["description"],
        },
    },
]
