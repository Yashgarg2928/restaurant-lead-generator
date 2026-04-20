"""
🔑 Key Manager — Multi-API Key Rotation System

Manages multiple API keys for both SerpAPI and Gemini.
- Round-robin distribution to spread load across keys
- Automatic failover when a key is exhausted (429/rate limited)
- Usage tracking per key
- Persistent usage stats across runs (saved to disk)
"""

import os
import json
import time
import threading
from datetime import datetime, date
from pathlib import Path
from collections import defaultdict

from rich.console import Console
from rich.table import Table

console = Console()


class APIKey:
    """Represents a single API key with usage tracking."""

    def __init__(self, key: str, service: str, daily_limit: int = None):
        self.key = key
        self.service = service
        self.daily_limit = daily_limit
        self.masked = f"{key[:6]}...{key[-4:]}" if len(key) > 10 else "***"

        # Usage tracking
        self.requests_today = 0
        self.total_requests = 0
        self.last_used = None
        self.exhausted = False
        self.exhausted_until = None  # timestamp when key might be available again
        self.errors = 0

    def is_available(self) -> bool:
        """Check if this key is available for use."""
        # Check if it was marked exhausted but the cooldown passed
        if self.exhausted and self.exhausted_until:
            if time.time() > self.exhausted_until:
                self.exhausted = False
                self.exhausted_until = None

        # Check daily limit
        if self.daily_limit and self.requests_today >= self.daily_limit:
            return False

        return not self.exhausted

    def mark_used(self):
        """Record a successful use of this key."""
        self.requests_today += 1
        self.total_requests += 1
        self.last_used = datetime.now().isoformat()

    def mark_exhausted(self, cooldown_seconds: int = 3600):
        """Mark this key as temporarily exhausted."""
        self.exhausted = True
        self.exhausted_until = time.time() + cooldown_seconds
        self.errors += 1
        console.print(
            f"  [yellow]⚠ Key {self.masked} ({self.service}) exhausted. "
            f"Cooling down for {cooldown_seconds}s[/yellow]"
        )

    def reset_daily(self):
        """Reset daily counter (call at start of each day)."""
        self.requests_today = 0
        self.exhausted = False
        self.exhausted_until = None

    def to_dict(self) -> dict:
        return {
            "masked": self.masked,
            "service": self.service,
            "requests_today": self.requests_today,
            "total_requests": self.total_requests,
            "last_used": self.last_used,
            "exhausted": self.exhausted,
            "exhausted_until": self.exhausted_until,
            "errors": self.errors,
        }


class KeyManager:
    """
    Manages multiple API keys with round-robin rotation and failover.

    Usage:
        km = KeyManager()
        km.load_keys()

        # Get a key for SerpAPI
        key = km.get_key("serpapi")

        # Mark it as used after successful call
        km.mark_used("serpapi", key)

        # Or mark it as exhausted if rate limited
        km.mark_exhausted("serpapi", key)
    """

    # Known daily limits for free tiers
    DAILY_LIMITS = {
        "serpapi": 250,    # 250 searches/month ≈ ~8/day
        "gemini": 1500,    # free tier RPD
    }

    # Monthly limits
    MONTHLY_LIMITS = {
        "serpapi": 250,
    }

    def __init__(self, stats_file: str = "key_usage_stats.json"):
        self._keys: dict[str, list[APIKey]] = defaultdict(list)
        self._current_index: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()
        self._stats_file = Path(stats_file)
        self._last_reset_date = None

    def load_keys(self):
        """Load API keys from environment variables."""
        # Load SerpAPI keys
        serpapi_keys_str = os.getenv("SERPAPI_KEYS", "")
        if serpapi_keys_str:
            keys = [k.strip() for k in serpapi_keys_str.split(",") if k.strip()]
            for key in keys:
                self._keys["serpapi"].append(
                    APIKey(key, "serpapi", self.DAILY_LIMITS.get("serpapi"))
                )

        # Load Gemini keys
        gemini_keys_str = os.getenv("GEMINI_API_KEYS", "")
        if gemini_keys_str:
            keys = [k.strip() for k in gemini_keys_str.split(",") if k.strip()]
            for key in keys:
                self._keys["gemini"].append(
                    APIKey(key, "gemini", self.DAILY_LIMITS.get("gemini"))
                )

        # Load persisted stats
        self._load_stats()

        # Reset daily counters if it's a new day
        self._check_daily_reset()

        # Print summary
        self._print_key_summary()

    def get_key(self, service: str) -> str:
        """
        Get the next available API key for a service using round-robin.
        Automatically skips exhausted keys.

        Returns:
            The API key string, or None if all keys are exhausted.
        """
        with self._lock:
            keys = self._keys.get(service, [])
            if not keys:
                # Only warn — caller decides if this is an error
                return None

            # Try each key starting from the current index
            attempts = 0
            while attempts < len(keys):
                idx = self._current_index[service] % len(keys)
                api_key = keys[idx]

                if api_key.is_available():
                    # Move to next key for next call (round-robin)
                    self._current_index[service] = (idx + 1) % len(keys)
                    return api_key.key

                # This key is exhausted, try next
                self._current_index[service] = (idx + 1) % len(keys)
                attempts += 1

            # All keys exhausted
            console.print(
                f"  [red]✗ All {len(keys)} {service} keys are exhausted![/red]"
            )
            return None

    def mark_used(self, service: str, key: str):
        """Mark a key as successfully used."""
        api_key = self._find_key(service, key)
        if api_key:
            api_key.mark_used()
            self._save_stats()

    def mark_exhausted(self, service: str, key: str, cooldown_seconds: int = 3600):
        """Mark a key as exhausted (rate limited)."""
        api_key = self._find_key(service, key)
        if api_key:
            api_key.mark_exhausted(cooldown_seconds)
            self._save_stats()

    def get_available_count(self, service: str) -> int:
        """Get the number of available keys for a service."""
        return sum(1 for k in self._keys.get(service, []) if k.is_available())

    def get_total_remaining(self, service: str) -> int:
        """Get total remaining requests across all keys for a service."""
        total = 0
        for k in self._keys.get(service, []):
            if k.is_available() and k.daily_limit:
                total += k.daily_limit - k.requests_today
            elif k.is_available():
                total += 999  # unlimited
        return total

    def _find_key(self, service: str, key: str) -> APIKey:
        """Find an APIKey object by its raw key string."""
        for api_key in self._keys.get(service, []):
            if api_key.key == key:
                return api_key
        return None

    def _check_daily_reset(self):
        """Reset daily counters if it's a new day."""
        today = date.today().isoformat()
        if self._last_reset_date != today:
            for service_keys in self._keys.values():
                for key in service_keys:
                    key.reset_daily()
            self._last_reset_date = today

    def _save_stats(self):
        """Persist usage stats to disk."""
        stats = {
            "last_reset_date": self._last_reset_date or date.today().isoformat(),
            "keys": {},
        }
        for service, keys in self._keys.items():
            stats["keys"][service] = [k.to_dict() for k in keys]

        try:
            with open(self._stats_file, "w") as f:
                json.dump(stats, f, indent=2)
        except Exception:
            pass  # Non-critical

    def _load_stats(self):
        """Load persisted usage stats from disk."""
        if not self._stats_file.exists():
            return

        try:
            with open(self._stats_file) as f:
                stats = json.load(f)

            self._last_reset_date = stats.get("last_reset_date")

            # Restore counters for matching keys
            for service, key_stats in stats.get("keys", {}).items():
                for i, ks in enumerate(key_stats):
                    if i < len(self._keys.get(service, [])):
                        api_key = self._keys[service][i]
                        api_key.total_requests = ks.get("total_requests", 0)
                        # Only restore daily counts if same day
                        if self._last_reset_date == date.today().isoformat():
                            api_key.requests_today = ks.get("requests_today", 0)
                        # Restore exhausted state — but only if cooldown hasn't expired
                        exhausted_until = ks.get("exhausted_until")
                        if exhausted_until and time.time() < exhausted_until:
                            api_key.exhausted = True
                            api_key.exhausted_until = exhausted_until
                        # If exhausted_until is missing or already passed, key is available
        except Exception:
            pass  # Non-critical

    def _print_key_summary(self):
        """Print a summary table of all loaded keys."""
        table = Table(title="🔑 API Key Manager", show_header=True)
        table.add_column("Service", style="cyan")
        table.add_column("Keys Loaded", justify="center")
        table.add_column("Available", justify="center", style="green")
        table.add_column("Total Requests", justify="center")

        for service, keys in self._keys.items():
            available = sum(1 for k in keys if k.is_available())
            total_reqs = sum(k.total_requests for k in keys)
            avail_style = "green" if available > 0 else "red"
            table.add_row(
                service.upper(),
                str(len(keys)),
                f"[{avail_style}]{available}[/{avail_style}]",
                str(total_reqs),
            )

        if self._keys:
            console.print(table)
        else:
            console.print("[red]⚠ No API keys loaded! Check your .env file.[/red]")


# Global instance
key_manager = KeyManager()
