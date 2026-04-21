"""
Analytics Engine
================
Tracks every click event for each shortened URL.
Provides aggregated stats: total clicks, unique visitors,
device breakdown, referrer sources, and hourly trends.

Design: Write-optimized in-memory store.
In production: Events would be streamed to Kafka,
consumed by a Spark/Flink job, and stored in ClickHouse or BigQuery.
"""

from collections import defaultdict
from datetime import datetime
import threading
import time


class AnalyticsEngine:
    def __init__(self):
        self.lock = threading.Lock()
        # {short_code: [event_dict, ...]}
        self.events: dict = defaultdict(list)
        # {short_code: set(ip_hashes)} for unique visitor count
        self.unique_visitors: dict = defaultdict(set)

    def record_click(self, short_code: str, client_ip: str,
                     user_agent: str = "", referrer: str = ""):
        """
        Record a click event for analytics.
        Called on every successful redirect.
        """
        event = {
            "timestamp": time.time(),
            "hour": datetime.now().strftime("%Y-%m-%d %H:00"),
            "device": self._parse_device(user_agent),
            "referrer": self._parse_referrer(referrer),
            "ip_hash": hash(client_ip),  # Hash for privacy
        }
        with self.lock:
            self.events[short_code].append(event)
            self.unique_visitors[short_code].add(hash(client_ip))

    def get_stats(self, short_code: str) -> dict:
        """Return aggregated analytics for a short code."""
        with self.lock:
            events = self.events.get(short_code, [])
            if not events:
                return {"short_code": short_code, "total_clicks": 0}

            # Hourly breakdown
            hourly = defaultdict(int)
            devices = defaultdict(int)
            referrers = defaultdict(int)

            for e in events:
                hourly[e["hour"]] += 1
                devices[e["device"]] += 1
                referrers[e["referrer"]] += 1

            return {
                "short_code": short_code,
                "total_clicks": len(events),
                "unique_visitors": len(self.unique_visitors.get(short_code, set())),
                "devices": dict(devices),
                "referrers": dict(referrers),
                "hourly_clicks": dict(sorted(hourly.items())),
                "first_click": datetime.fromtimestamp(events[0]["timestamp"]).isoformat(),
                "last_click": datetime.fromtimestamp(events[-1]["timestamp"]).isoformat(),
            }

    def _parse_device(self, user_agent: str) -> str:
        ua = user_agent.lower()
        if "mobile" in ua or "android" in ua or "iphone" in ua:
            return "mobile"
        elif "tablet" in ua or "ipad" in ua:
            return "tablet"
        return "desktop"

    def _parse_referrer(self, referrer: str) -> str:
        if not referrer:
            return "direct"
        if "google" in referrer:
            return "google"
        if "twitter" in referrer or "t.co" in referrer:
            return "twitter"
        if "facebook" in referrer:
            return "facebook"
        if "linkedin" in referrer:
            return "linkedin"
        return "other"

    def global_stats(self) -> dict:
        """Overall system analytics."""
        total_clicks = sum(len(v) for v in self.events.values())
        return {
            "total_urls_tracked": len(self.events),
            "total_clicks_all_time": total_clicks,
        }
