"""Shared utilities for agent nodes."""


def cut_text(text: str, head: int = 1000, tail: int = 1000) -> str:
    """Head+tail cut: if text exceeds head+tail chars, keep the first `head`
    and the last `tail` characters with a truncation marker in between."""
    if len(text) <= head + tail:
        return text
    return f"{text[:head]}\n[... truncated {len(text) - head - tail} chars ...]\n{text[-tail:]}"


def extract_last_text(content: list) -> str:
    """Extract the last TextBlock from an Anthropic API response content list.

    Handles markdown code fences that some models emit around JSON.
    """
    for block in reversed(content):
        if hasattr(block, "text"):
            raw = block.text.strip()
            if raw.startswith("```"):
                parts = raw.split("```")
                raw = parts[1] if len(parts) > 1 else raw
                if raw.startswith("json"):
                    raw = raw[4:]
            return raw.strip()
    return ""
