"""
⏱️ Rate Limiter — Prevents hitting API rate limits.
"""

import time
import threading
from collections import defaultdict


class RateLimiter:
    """
    Token bucket rate limiter.
    Ensures we don't exceed API rate limits per minute.
    """

    def __init__(self, requests_per_minute: int = 10):
        self.rpm = requests_per_minute
        self.interval = 60.0 / requests_per_minute
        self._last_call: dict[str, float] = defaultdict(float)
        self._lock = threading.Lock()

    def wait(self, service: str = "default"):
        """Wait if necessary to stay within rate limits."""
        with self._lock:
            now = time.time()
            elapsed = now - self._last_call[service]
            if elapsed < self.interval:
                sleep_time = self.interval - elapsed
                time.sleep(sleep_time)
            self._last_call[service] = time.time()


# Pre-configured rate limiters
serpapi_limiter = RateLimiter(requests_per_minute=5)   # Conservative for free tier
gemini_limiter = RateLimiter(requests_per_minute=15)   # Gemini allows more
