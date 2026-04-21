"""
URL Shortener API
=================
RESTful API built with Flask.

Endpoints:
  POST /shorten          - Create a short URL
  GET  /<short_code>     - Redirect to original URL
  GET  /api/stats/<code> - Get analytics for a URL
  DELETE /api/<code>     - Delete a short URL
  GET  /api/system/stats - System-wide health & metrics

Architecture:
  Request -> Rate Limiter -> Cache Check -> DB Lookup -> Redirect
                                ↓ miss
                          DB Lookup -> Cache Write -> Redirect
"""

from flask import Flask, request, jsonify, redirect
import re
import time

# Core modules
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.base62 import generate_short_code
from core.cache import LRUCache
from core.rate_limiter import RateLimiter
from core.analytics import AnalyticsEngine
from core.store import URLStore, URLRecord
from core.consistent_hash import ConsistentHashRing

app = Flask(__name__)

# ── Initialize all components ─────────────────────────────────────────────────
cache        = LRUCache(capacity=1000, default_ttl=3600)
rate_limiter = RateLimiter(max_requests=100, window_seconds=60)
analytics    = AnalyticsEngine()
store        = URLStore()
hash_ring    = ConsistentHashRing(virtual_nodes=150)

# Simulate 3 database nodes in the hash ring
for node in ["db-node-1", "db-node-2", "db-node-3"]:
    hash_ring.add_node(node)

# ── Helpers ───────────────────────────────────────────────────────────────────
URL_REGEX = re.compile(
    r'^https?://'
    r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|'
    r'localhost|'
    r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'
    r'(?::\d+)?'
    r'(?:/?|[/?]\S+)$', re.IGNORECASE
)

def validate_url(url: str) -> bool:
    return bool(URL_REGEX.match(url))

def get_client_ip() -> str:
    # In production: parse X-Forwarded-For header (behind load balancer)
    return request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1")


# ── RATE LIMIT DECORATOR ──────────────────────────────────────────────────────
def rate_limited(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        ip = get_client_ip()
        allowed, info = rate_limiter.is_allowed(ip)
        if not allowed:
            return jsonify({
                "error": "Rate limit exceeded",
                "retry_after_seconds": info["retry_after_seconds"],
                "message": info["message"]
            }), 429
        return f(*args, **kwargs)
    return decorated


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/shorten", methods=["POST"])
@rate_limited
def shorten_url():
    """
    Create a short URL.

    Request body:
      {
        "url": "https://example.com/very/long/path",
        "custom_code": "mycode",   (optional)
        "ttl_days": 7              (optional, default: never expire)
      }

    Response:
      {
        "short_code": "4f3kB2",
        "short_url": "http://short.ly/4f3kB2",
        "long_url": "https://example.com/...",
        "db_node": "db-node-2"   (which node stores it)
      }
    """
    data = request.get_json(silent=True)
    if not data or "url" not in data:
        return jsonify({"error": "Missing 'url' in request body"}), 400

    long_url = data["url"].strip()
    if not validate_url(long_url):
        return jsonify({"error": "Invalid URL format. Must start with http:// or https://"}), 400

    # Deduplication: return existing short code if URL already shortened
    existing = store.get_by_long_url(long_url)
    if existing and existing.is_active and not existing.is_expired():
        return jsonify({
            "short_code": existing.short_code,
            "short_url": f"http://short.ly/{existing.short_code}",
            "long_url": long_url,
            "deduplicated": True,
            "db_node": hash_ring.get_node(existing.short_code),
        }), 200

    # Custom short code
    custom_code = data.get("custom_code", "").strip()
    if custom_code:
        if store.get_by_short_code(custom_code):
            return jsonify({"error": f"Custom code '{custom_code}' already taken"}), 409
        short_code = custom_code
    else:
        uid = store.get_next_id()
        short_code = generate_short_code(long_url, uid)

    # TTL
    ttl_days = data.get("ttl_days")
    expires_at = (time.time() + ttl_days * 86400) if ttl_days else None

    # Save to store (simulated DB)
    record = URLRecord(
        short_code=short_code,
        long_url=long_url,
        expires_at=expires_at,
        created_by=get_client_ip()
    )
    store.save(record)

    # Warm the cache immediately
    cache.put(short_code, long_url)

    # Determine which DB node would store this (consistent hashing)
    db_node = hash_ring.get_node(short_code)

    return jsonify({
        "short_code": short_code,
        "short_url": f"http://short.ly/{short_code}",
        "long_url": long_url,
        "expires_at": expires_at,
        "db_node": db_node,
        "deduplicated": False,
    }), 201


@app.route("/<short_code>", methods=["GET"])
def redirect_url(short_code: str):
    """
    Redirect to original URL.

    Flow:
      1. Check LRU cache (fast path, ~<1ms)
      2. On cache miss: check DB (~10ms)
      3. Record analytics event (async in production)
      4. Return 301/302 redirect

    301 = Permanent redirect (browser caches it - reduces server load)
    302 = Temporary redirect (every request hits server - accurate analytics)
    We use 302 to ensure analytics are captured.
    """
    # 1. Cache lookup (fast path)
    long_url = cache.get(short_code)

    if long_url is None:
        # 2. Cache miss: go to DB
        record = store.get_by_short_code(short_code)

        if not record:
            return jsonify({"error": f"Short code '{short_code}' not found"}), 404

        if not record.is_active:
            return jsonify({"error": "This URL has been deleted"}), 410

        if record.is_expired():
            return jsonify({"error": "This URL has expired"}), 410

        long_url = record.long_url
        # Populate cache to speed up future requests
        cache.put(short_code, long_url)

    # 3. Record click
    store.increment_clicks(short_code)
    analytics.record_click(
        short_code=short_code,
        client_ip=get_client_ip(),
        user_agent=request.headers.get("User-Agent", ""),
        referrer=request.headers.get("Referer", "")
    )

    # 4. Redirect (302 = temporary, ensures analytics hit server each time)
    return redirect(long_url, code=302)


@app.route("/api/stats/<short_code>", methods=["GET"])
def get_stats(short_code: str):
    """Get click analytics for a short URL."""
    record = store.get_by_short_code(short_code)
    if not record:
        return jsonify({"error": "Short code not found"}), 404

    click_stats = analytics.get_stats(short_code)
    return jsonify({
        **record.to_dict(),
        "analytics": click_stats,
    }), 200


@app.route("/api/<short_code>", methods=["DELETE"])
@rate_limited
def delete_url(short_code: str):
    """Soft-delete a short URL (marks inactive, doesn't erase from DB)."""
    if store.delete(short_code):
        cache.delete(short_code)
        return jsonify({"message": f"'{short_code}' deleted successfully"}), 200
    return jsonify({"error": "Short code not found"}), 404


@app.route("/api/system/stats", methods=["GET"])
def system_stats():
    """System health and performance metrics."""
    return jsonify({
        "database": store.stats(),
        "cache": cache.stats(),
        "rate_limiter": rate_limiter.stats(),
        "analytics": analytics.global_stats(),
        "hash_ring": {
            "nodes": list(hash_ring.nodes),
            "distribution": hash_ring.get_distribution(),
        }
    }), 200


@app.route("/", methods=["GET"])
def health():
    return jsonify({
        "service": "URL Shortener",
        "status": "healthy",
        "version": "1.0.0",
        "endpoints": {
            "shorten":      "POST /shorten",
            "redirect":     "GET  /<short_code>",
            "stats":        "GET  /api/stats/<short_code>",
            "delete":       "DELETE /api/<short_code>",
            "system_stats": "GET  /api/system/stats",
        }
    }), 200


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
