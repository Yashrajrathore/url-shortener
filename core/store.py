"""
URL Store (Database Layer)
==========================
In-memory store simulating a database.
In production: PostgreSQL or DynamoDB for persistence.

Schema:
  urls table:
    short_code  TEXT PRIMARY KEY
    long_url    TEXT NOT NULL
    created_at  TIMESTAMP
    expires_at  TIMESTAMP (nullable)
    created_by  TEXT (IP or user ID)
    is_active   BOOLEAN

  Counter: Global atomic counter for unique ID generation.
           In production: Redis INCR or Zookeeper for distributed counter.
"""

import time
import threading
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class URLRecord:
    short_code: str
    long_url: str
    created_at: float = field(default_factory=time.time)
    expires_at: Optional[float] = None
    created_by: str = "anonymous"
    is_active: bool = True
    click_count: int = 0

    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return time.time() > self.expires_at

    def to_dict(self) -> dict:
        return {
            "short_code": self.short_code,
            "long_url": self.long_url,
            "short_url": f"http://short.ly/{self.short_code}",
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "created_by": self.created_by,
            "is_active": self.is_active,
            "click_count": self.click_count,
        }


class URLStore:
    def __init__(self):
        self._store: dict = {}           # short_code -> URLRecord
        self._reverse: dict = {}         # long_url -> short_code (dedup)
        self._counter: int = 1000000     # Start from 1M for longer codes
        self._lock = threading.Lock()

    def get_next_id(self) -> int:
        """Thread-safe auto-increment counter."""
        with self._lock:
            self._counter += 1
            return self._counter

    def save(self, record: URLRecord):
        with self._lock:
            self._store[record.short_code] = record
            self._reverse[record.long_url] = record.short_code

    def get_by_short_code(self, short_code: str) -> Optional[URLRecord]:
        return self._store.get(short_code)

    def get_by_long_url(self, long_url: str) -> Optional[URLRecord]:
        """Check if URL already shortened (deduplication)."""
        short_code = self._reverse.get(long_url)
        if short_code:
            return self._store.get(short_code)
        return None

    def increment_clicks(self, short_code: str):
        with self._lock:
            if short_code in self._store:
                self._store[short_code].click_count += 1

    def delete(self, short_code: str) -> bool:
        with self._lock:
            if short_code in self._store:
                record = self._store[short_code]
                record.is_active = False
                del self._reverse[record.long_url]
                return True
            return False

    def stats(self) -> dict:
        active = sum(1 for r in self._store.values() if r.is_active)
        return {
            "total_urls": len(self._store),
            "active_urls": active,
            "deleted_urls": len(self._store) - active,
        }
