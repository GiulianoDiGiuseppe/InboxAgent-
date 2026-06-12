"""Publishes an EmailEvent to the Redis Stream."""
import json

import redis
import structlog

from schemas.event_schema import EmailEvent

log = structlog.get_logger(__name__)

STREAM_NAME = "email:inbox"


def publish(r: redis.Redis, event: EmailEvent) -> str:
    """Serializes an EmailEvent and writes it to email:inbox. Returns the Redis message ID."""
    payload = {}
    data = json.loads(event.model_dump_json(by_alias=True))

    # Redis XADD requires a flat dict of strings
    for k, v in data.items():
        payload[k] = json.dumps(v) if isinstance(v, (dict, list)) else str(v)

    msg_id = r.xadd(STREAM_NAME, payload)
    log.info("event_published", stream=STREAM_NAME, redis_id=msg_id, message_id=event.message_id)
    return msg_id
