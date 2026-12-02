"""Write the lesson overnight at half price (Anthropic's Message Batches API).

1:00 a.m.  submit   read your replies, then send the three parts of today's lesson as one batch
6:30 a.m.  collect  pick up the parts; checks, running the examples, the review and any rewrite happen as usual

If the batch isn't finished by 6:30, the collector waits up to 15 minutes, then cancels it and the lesson is
written straight away at the normal price, so a morning is never lost. Nothing is paid twice: a cancelled batch
only bills what it had already finished.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Callable

import anthropic
from pydantic import BaseModel

from .lesson import PART_MODELS, SCHEMAS

log = logging.getLogger(__name__)

PENDING = "pending.json"
WAIT_MINUTES = 15
EFFORT = "medium"


def submit(client, writer, day: int, feedback, today: date, store, prefix: str,
           models: dict[str, str] = PART_MODELS) -> str:
    """Send today's three parts as one batch and remember it. Returns the batch id."""
    from ..llm import guard_credits

    system = [{"type": "text", "text": writer.system, "cache_control": {"type": "ephemeral"}}]
    requests = []
    for name, content in writer.first_requests(day, feedback, today).items():
        schema = SCHEMAS[name]
        fmt = {"type": "json_schema", "schema": anthropic.transform_schema(schema.model_json_schema())}
        requests.append({"custom_id": name, "params": {
            "model": models[name], "max_tokens": 16000, "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": EFFORT, "format": fmt}}})
    batch = guard_credits(lambda: client.messages.batches.create(requests=requests))
    store.put_bytes(prefix + PENDING, json.dumps({"day": day, "date": today.isoformat(), "batch": batch.id,
                                                  "models": models}).encode(), "application/json")
    return batch.id


def collect(client, store, prefix: str, day: int, today: date, wait_minutes: int = WAIT_MINUTES,
            poll_seconds: int = 30, sleep: Callable[[float], None] = time.sleep) -> dict[str, BaseModel]:
    """The parts that came back for today's lesson ({} when there's no batch, it failed, or it ran late)."""
    from ..llm import METER

    raw = store.get_bytes(prefix + PENDING)
    if not raw:
        return {}
    pending = json.loads(raw)
    if pending.get("day") != day or pending.get("date") != today.isoformat():
        return {}  # yesterday's leftover, or a different day: write normally
    batch = client.messages.batches.retrieve(pending["batch"])
    waited = 0.0
    while batch.processing_status != "ended" and waited < wait_minutes * 60:
        sleep(poll_seconds)
        waited += poll_seconds
        batch = client.messages.batches.retrieve(batch.id)
    if batch.processing_status != "ended":
        log.warning("lesson batch %s not ready after %d minutes; writing directly", batch.id, wait_minutes)
        try:
            client.messages.batches.cancel(batch.id)
        except anthropic.APIError as e:  # already ending: nothing to cancel
            log.info("cancel %s: %s", batch.id, e)
        return {}
    parts: dict[str, BaseModel] = {}
    for result in client.messages.batches.results(batch.id):
        r = result.result
        name = result.custom_id
        if r.type != "succeeded" or name not in SCHEMAS:
            log.warning("lesson part %s: %s", name, r.type)
            continue
        msg = r.message
        METER.record("daily lesson (overnight)", pending["models"].get(name, "claude-sonnet-5-5"), msg.usage, batch=True)
        log.info("%s: %s in, %s out", name, msg.usage.input_tokens, msg.usage.output_tokens)
        if msg.stop_reason in ("refusal", "max_tokens"):
            continue
        text = next((b.text for b in msg.content if b.type == "text"), "")
        try:
            parts[name] = SCHEMAS[name].model_validate_json(text)
        except ValueError as e:
            log.warning("lesson part %s didn't parse: %s", name, e)
    store.put_bytes(prefix + PENDING, b"{}", "application/json")
    return parts
