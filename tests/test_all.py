"""
Test Suite
==========
Tests for all core components + API endpoints.
Run with: python -m pytest tests/ -v
"""

import sys
import os
import time
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.base62 import encode, decode, generate_short_code
from core.cache import LRUCache
from core.rate_limiter import RateLimiter
from core.consistent_hash import ConsistentHashRing
from core.store import URLStore, URLRecord
from app import app


# ═══════════════════════════════════════════════════════════════════════════════
# BASE62 TESTS
# ═══════════════════════════════════════════════════════════════════════════════
class TestBase62:
    def test_encode_decode_roundtrip(self):
        for n in [1, 100, 9999, 1_000_000, 56_800_235_583]:
            assert decode(encode(n)) == n

    def test_encode_zero(self):
        assert encode(0) == "0"

    def test_different_ids_give_different_codes(self):
        codes = {encode(i) for i in range(1000)}
        assert len(codes) == 1000  # All unique

    def test_short_code_is_alphanumeric(self):
        code = encode(123456)
        assert code.isalnum()

    def test_large_number(self):
        # 62^6 = 56.8 billion, enough for massive scale
        code = encode(56_800_235_583)
        assert len(code) <= 7


# ═══════════════════════════════════════════════════════════════════════════════
# LRU CACHE TESTS
# ═══════════════════════════════════════════════════════════════════════════════
class TestLRUCache:
    def test_basic_put_get(self):
        c = LRUCache(capacity=10)
        c.put("abc", "https://example.com")
        assert c.get("abc") == "https://example.com"

    def test_cache_miss_returns_none(self):
        c = LRUCache(capacity=10)
        assert c.get("nonexistent") is None

    def test_eviction_at_capacity(self):
        c = LRUCache(capacity=3)
        c.put("a", "url1")
        c.put("b", "url2")
        c.put("c", "url3")
        c.put("d", "url4")  # Should evict "a" (LRU)
        assert c.get("a") is None
        assert c.get("d") == "url4"
        assert c.evictions == 1

    def test_access_updates_lru_order(self):
        c = LRUCache(capacity=3)
        c.put("a", "url1")
        c.put("b", "url2")
        c.put("c", "url3")
        c.get("a")           # Access "a", making "b" the LRU
        c.put("d", "url4")   # Should evict "b", not "a"
        assert c.get("a") == "url1"
        assert c.get("b") is None

    def test_ttl_expiry(self):
        c = LRUCache(capacity=10, default_ttl=1)
        c.put("x", "value", ttl=1)
        assert c.get("x") == "value"
        time.sleep(1.1)
        assert c.get("x") is None

    def test_hit_rate_calculation(self):
        c = LRUCache(capacity=10)
        c.put("k", "v")
        c.get("k")   # hit
        c.get("k")   # hit
        c.get("z")   # miss
        assert c.hit_rate() == pytest.approx(66.67, rel=0.01)

    def test_delete(self):
        c = LRUCache(capacity=10)
        c.put("key", "val")
        c.delete("key")
        assert c.get("key") is None


# ═══════════════════════════════════════════════════════════════════════════════
# RATE LIMITER TESTS
# ═══════════════════════════════════════════════════════════════════════════════
class TestRateLimiter:
    def test_allows_under_limit(self):
        rl = RateLimiter(max_requests=5, window_seconds=60)
        for _ in range(5):
            allowed, info = rl.is_allowed("1.2.3.4")
            assert allowed is True

    def test_blocks_over_limit(self):
        rl = RateLimiter(max_requests=3, window_seconds=60)
        for _ in range(3):
            rl.is_allowed("1.2.3.4")
        allowed, info = rl.is_allowed("1.2.3.4")
        assert allowed is False
        assert info["remaining"] == 0

    def test_different_ips_independent(self):
        rl = RateLimiter(max_requests=2, window_seconds=60)
        rl.is_allowed("1.1.1.1")
        rl.is_allowed("1.1.1.1")
        rl.is_allowed("1.1.1.1")  # Should block 1.1.1.1
        allowed, _ = rl.is_allowed("2.2.2.2")  # Should still allow 2.2.2.2
        assert allowed is True

    def test_reset_clears_limit(self):
        rl = RateLimiter(max_requests=1, window_seconds=60)
        rl.is_allowed("1.2.3.4")
        allowed, _ = rl.is_allowed("1.2.3.4")
        assert allowed is False
        rl.reset("1.2.3.4")
        allowed, _ = rl.is_allowed("1.2.3.4")
        assert allowed is True


# ═══════════════════════════════════════════════════════════════════════════════
# CONSISTENT HASH TESTS
# ═══════════════════════════════════════════════════════════════════════════════
class TestConsistentHash:
    def test_get_node_returns_valid_node(self):
        ring = ConsistentHashRing(virtual_nodes=10)
        ring.add_node("node-1")
        ring.add_node("node-2")
        result = ring.get_node("some-short-code")
        assert result in {"node-1", "node-2"}

    def test_same_key_always_maps_to_same_node(self):
        ring = ConsistentHashRing(virtual_nodes=50)
        ring.add_node("node-1")
        ring.add_node("node-2")
        ring.add_node("node-3")
        node = ring.get_node("test-key")
        for _ in range(100):
            assert ring.get_node("test-key") == node

    def test_minimal_reshuffling_on_node_removal(self):
        """Consistent hashing should only move ~1/N keys when removing a node."""
        ring = ConsistentHashRing(virtual_nodes=150)
        nodes = ["node-1", "node-2", "node-3"]
        for n in nodes:
            ring.add_node(n)

        keys = [f"key-{i}" for i in range(300)]
        before = {k: ring.get_node(k) for k in keys}

        ring.remove_node("node-3")
        after = {k: ring.get_node(k) for k in keys}

        changed = sum(1 for k in keys if before[k] != after[k])
        # Should change ~1/3 of keys, not all of them
        assert changed < len(keys) * 0.5, f"Too many keys moved: {changed}"

    def test_empty_ring_raises(self):
        ring = ConsistentHashRing()
        with pytest.raises(Exception):
            ring.get_node("any-key")


# ═══════════════════════════════════════════════════════════════════════════════
# API ENDPOINT TESTS
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


class TestAPI:
    def test_health_check(self, client):
        res = client.get("/")
        assert res.status_code == 200
        assert res.json["status"] == "healthy"

    def test_shorten_valid_url(self, client):
        res = client.post("/shorten", json={"url": "https://www.google.com/search?q=python"})
        assert res.status_code == 201
        assert "short_code" in res.json
        assert "short_url" in res.json

    def test_shorten_invalid_url(self, client):
        res = client.post("/shorten", json={"url": "not-a-url"})
        assert res.status_code == 400

    def test_shorten_missing_url(self, client):
        res = client.post("/shorten", json={})
        assert res.status_code == 400

    def test_shorten_deduplication(self, client):
        url = "https://www.example.com/dedup-test"
        res1 = client.post("/shorten", json={"url": url})
        res2 = client.post("/shorten", json={"url": url})
        assert res1.json["short_code"] == res2.json["short_code"]
        assert res2.json["deduplicated"] is True

    def test_redirect_valid_code(self, client):
        res = client.post("/shorten", json={"url": "https://www.github.com"})
        code = res.json["short_code"]
        redir = client.get(f"/{code}")
        assert redir.status_code == 302

    def test_redirect_unknown_code(self, client):
        res = client.get("/zzz999")
        assert res.status_code == 404

    def test_custom_short_code(self, client):
        res = client.post("/shorten", json={
            "url": "https://www.linkedin.com/in/yashraj-rathore20",
            "custom_code": "yashraj"
        })
        assert res.status_code == 201
        assert res.json["short_code"] == "yashraj"

    def test_custom_code_conflict(self, client):
        client.post("/shorten", json={"url": "https://a.com", "custom_code": "taken"})
        res = client.post("/shorten", json={"url": "https://b.com", "custom_code": "taken"})
        assert res.status_code == 409

    def test_delete_url(self, client):
        res = client.post("/shorten", json={"url": "https://delete-me.com"})
        code = res.json["short_code"]
        del_res = client.delete(f"/api/{code}")
        assert del_res.status_code == 200
        redir = client.get(f"/{code}")
        assert redir.status_code == 410

    def test_stats_endpoint(self, client):
        res = client.post("/shorten", json={"url": "https://stats-test.com"})
        code = res.json["short_code"]
        client.get(f"/{code}")
        client.get(f"/{code}")
        stats = client.get(f"/api/stats/{code}")
        assert stats.status_code == 200
        assert stats.json["analytics"]["total_clicks"] == 2

    def test_system_stats(self, client):
        res = client.get("/api/system/stats")
        assert res.status_code == 200
        assert "cache" in res.json
        assert "rate_limiter" in res.json
        assert "hash_ring" in res.json
