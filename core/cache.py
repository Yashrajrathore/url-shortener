"""
LRU Cache (Simulates Redis Layer)
===================================
Least Recently Used cache with TTL (Time To Live) support.

In production: This would be a Redis cluster.
Here we implement it from scratch using:
  - OrderedDict for O(1) move-to-end operations
  - TTL per entry to auto-expire stale mappings

Design decisions:
  - Cache stores short_code -> long_url mappings
  - Hot URLs (frequently accessed) stay in cache
  - Cold URLs get evicted when capacity is hit
  - TTL prevents stale data from persisting forever

Performance:
  - get(): O(1) average
  - put(): O(1) average
  - Cache hit avoids DB lookup entirely (~10ms -> <1ms)
"""

from collections import OrderedDict
import time
import threading


class LRUCache:
    def __init__(self, capacity: int = 1000, default_ttl: int = 3600):
        """
        Args:
            capacity: Max number of entries before eviction
            default_ttl: Time-to-live in seconds (default 1 hour)
        """
        self.capacity = capacity
        self.default_ttl = default_ttl
        self.cache: OrderedDict = OrderedDict()  # {key: (value, expiry_timestamp)}
        self.lock = threading.Lock()  # Thread-safe for concurrent requests

        # Metrics
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def get(self, key: str):
        """
        Retrieve value. Returns None on miss or expiry.
        Moves accessed key to end (most recently used).
        """
        with self.lock:
            if key not in self.cache:
                self.misses += 1
                return None

            value, expiry = self.cache[key]

            # Check TTL expiry
            if time.time() > expiry:
                del self.cache[key]
                self.misses += 1
                return None

            # Move to end = most recently used
            self.cache.move_to_end(key)
            self.hits += 1
            return value

    def put(self, key: str, value, ttl: int = None):
        """
        Insert or update key. Evicts LRU entry if at capacity.
        """
        ttl = ttl or self.default_ttl
        expiry = time.time() + ttl

        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
            self.cache[key] = (value, expiry)

            if len(self.cache) > self.capacity:
                # Evict least recently used (first item)
                self.cache.popitem(last=False)
                self.evictions += 1

    def delete(self, key: str):
        """Remove a key explicitly (e.g., when URL is deleted)."""
        with self.lock:
            if key in self.cache:
                del self.cache[key]

    def hit_rate(self) -> float:
        """Returns cache hit rate as percentage."""
        total = self.hits + self.misses
        return round((self.hits / total) * 100, 2) if total > 0 else 0.0

    def stats(self) -> dict:
        return {
            "size": len(self.cache),
            "capacity": self.capacity,
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
            "hit_rate_percent": self.hit_rate(),
        }
