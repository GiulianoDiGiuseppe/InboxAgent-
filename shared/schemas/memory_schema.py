from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class RagResult(BaseModel):
    document: str
    metadata: dict[str, Any]
    distance: float
