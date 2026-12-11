"""Admission and resilience hooks for the streaming gateway."""
from __future__ import annotations

import random
import threading
import time

# --------------------------------------------------------------------------
# Tunables. The lab reads these; justify each value in REPORT.md.
# --------------------------------------------------------------------------
CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",
    "max_attempts": 2,               # total tries per model (1 = no retry)
    "request_timeout_s": 10.0,       # per provider call
    "max_inflight": 11,            # gateway concurrency cap (C)
    "tenant_rate_per_s": 8.0,     # token-bucket refill per tenant, requests/s (C)
    "tenant_burst": 12,            # token-bucket capacity per tenant (C)
    "breaker_failure_threshold": 5,  # consecutive failures that open the breaker (B)
    "breaker_reset_s": 2.0,          # how long the breaker stays open (B)
}


# --------------------------------------------------------------------------
# B1 · Retry with backoff
# --------------------------------------------------------------------------
def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Full jitter above the provider's minimum wait, in seconds."""
    ceiling = min(0.2, 0.04 * 2 ** min(max(0, attempt - 1), 3))
    return max(0.0, retry_after_s or 0.0) + rng.uniform(0.0, ceiling)


def is_retryable(status: int) -> bool:
    return status in (429, 502, 503, 504)


# --------------------------------------------------------------------------
# B2 · Circuit breaker (one instance per model)
# --------------------------------------------------------------------------
class CircuitBreaker:
    """Serialize state transitions and admit a single recovery probe."""

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self.failures = 0
        self.retry_at = 0.0
        self.generation = 0
        self.lock = threading.Lock()
        self.caller = threading.local()

    def allow(self) -> bool:
        with self.lock:
            if self.state == "open":
                if now() < self.retry_at:
                    return False
                self.state = "half_open"
            elif self.state == "half_open":
                return False
            self.caller.generation = self.generation
            return True

    def record(self, success: bool) -> None:
        with self.lock:
            # Completions from calls admitted before a transition can arrive late.
            if getattr(self.caller, "generation", None) != self.generation:
                return
            if success:
                self.failures = 0
                if self.state == "half_open":
                    self.generation += 1
                    self.state = "closed"
                return
            self.failures += 1
            if self.state == "half_open" or self.failures >= self.failure_threshold:
                self.generation += 1
                self.state = "open"
                self.retry_at = now() + self.reset_s


# --------------------------------------------------------------------------
# C1 · Per-tenant token bucket
# --------------------------------------------------------------------------
class TokenBucket:
    """One burst-limited admission budget per tenant."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self.tokens = float(burst)
        self.updated = now()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            current = now()
            self.tokens = min(self.burst, self.tokens + (current - self.updated) * self.rate_per_s)
            self.updated = current
            if self.tokens < 1:
                return False
            self.tokens -= 1
            return True


# --------------------------------------------------------------------------
# C2 · Admission control / load shedding
# --------------------------------------------------------------------------
def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Bound queueing even before the gateway has enough latency samples."""
    return inflight >= CONFIG["max_inflight"]


def now() -> float:
    return time.monotonic()
