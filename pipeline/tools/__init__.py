from .memory_tools import READ_MEMORY_TOOLS, WRITE_MEMORY_TOOLS
from .db_tools import READ_DB_TOOLS, WRITE_DB_TOOLS
from .executor import execute_tool

# Tools available to the triage/analyze agent (read-only)
ANALYZER_TOOLS = READ_MEMORY_TOOLS + READ_DB_TOOLS

# Tools available to the draft agent (read + write)
DRAFT_TOOLS = READ_MEMORY_TOOLS + READ_DB_TOOLS + WRITE_MEMORY_TOOLS

__all__ = [
    "READ_MEMORY_TOOLS",
    "WRITE_MEMORY_TOOLS",
    "READ_DB_TOOLS",
    "WRITE_DB_TOOLS",
    "ANALYZER_TOOLS",
    "DRAFT_TOOLS",
    "execute_tool",
]
