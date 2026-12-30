"""Run-local counters. Never retain requests, credentials or model text."""
import os
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation

_current = ContextVar("grading_usage", default=None)


def _rate(direction):
    raw = os.getenv(f"LLM_{direction}_USD_PER_MILLION", "").strip()
    try:
        value = Decimal(raw)
        if value.is_finite() and 0 <= value <= 1_000_000 and value.as_tuple().exponent >= -12:
            return value
    except InvalidOperation:
        pass
    return None


class Usage:
    def __init__(self):
        self.calls = []
        self.rates = (_rate("INPUT"), _rate("OUTPUT"))

    @contextmanager
    def observe(self, turn_id):
        token = _current.set((self, turn_id))
        try:
            yield
        finally:
            _current.reset(token)

    def summary(self):
        complete = all(c["estimated_usd"] is not None for c in self.calls)
        return {
            "calls": self.calls,
            "call_count": len(self.calls),
            "http_attempts": sum(c["http_attempts"] for c in self.calls),
            "unknown_usage": sum(c["input_tokens"] is None or c["output_tokens"] is None for c in self.calls),
            "input_tokens": sum(c["input_tokens"] or 0 for c in self.calls),
            "output_tokens": sum(c["output_tokens"] or 0 for c in self.calls),
            "usd_per_million": [float(r) if r is not None else None for r in self.rates],
            "estimated_usd": round(sum(c["estimated_usd"] for c in self.calls), 12) if complete else None,
        }


def sent_request():
    scope = _current.get()
    if scope and scope[0].calls:
        scope[0].calls[-1]["http_attempts"] += 1


def complete(adapter, messages, **kwargs):
    scope = _current.get()
    if not scope:
        return adapter.complete(messages, **kwargs)
    usage, turn_id = scope
    model = getattr(adapter, "model", None)
    call = dict(turn_id=turn_id, model=model if isinstance(model, str) else None,
                model_version=None, temperature=kwargs.get("temperature"), http_attempts=0,
                input_tokens=None, output_tokens=None, estimated_usd=None, status="error")
    usage.calls.append(call)
    result = adapter.complete(messages, **kwargs)
    call["status"] = "returned"
    version = result.get("model")
    if isinstance(version, str):
        call["model_version"] = version
    counts = (result.get("usage") or {}) if result.get("usage_available", True) else {}
    for key, field in [("in", "input_tokens"), ("out", "output_tokens")]:
        n = counts.get(key)
        if type(n) is int and n >= 0:
            call[field] = n
    a, b = call["input_tokens"], call["output_tokens"]
    x, y = usage.rates
    if None not in (a, b, x, y):
        call["estimated_usd"] = float((a * x + b * y) / 1_000_000)
    return result


def record_cached(adapter, result):
    """Record a judge-cache hit: no HTTP request, no tokens billed, model still shown."""
    scope = _current.get()
    if not scope:
        return
    usage, turn_id = scope
    model = getattr(adapter, "model", None)
    version = result.get("model")
    usage.calls.append(dict(
        turn_id=turn_id, model=model if isinstance(model, str) else None,
        model_version=version if isinstance(version, str) else None, temperature=0.0,
        http_attempts=0, input_tokens=0, output_tokens=0, estimated_usd=0.0, status="cached",
    ))
