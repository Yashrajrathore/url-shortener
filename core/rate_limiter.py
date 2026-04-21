"""
Sliding Window Rate Limiter
============================
Prevents abuse by limiting requests per IP per time window.

Why sliding window over fixed window?
  Fixed window: A user can make 200 requests in the last 1 second
                of minute 1 and 200 in the first 1 second of minute 2
                = 400 requests in 2 seconds. Bypass!

  Sliding window: Always looks at the last N seconds from NOW.
                  No boundary exploit possible.

Algorithm:
  - Store a deque of timestamps per IP
  - On each request, remove timestamps older than window
  - If remaining count >= limit, reject the request
  - Otherwise, append current timestamp and allow

Complexity: O(n) per request where n = requests in window
            In practice n is small (rate limit threshold)
"""

from collections import defaultdict, deque
import time
import threading


class RateLimiter:
    def __init__(self, max_requests: int = 100, window_seconds: int = 60):
        """
        Args:
            max_requests: Max allowed requests per window per IP
            window_seconds: Size of the sliding window in seconds
        """
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests: dict = defaultdict(deque)  # {ip: deque([timestamps])}
        self.lock = threading.Lock()
        self.blocked_count = 0

    def is_allowed(self, client_ip: str) -> tuple[bool, dict]:
        """
        Check if request from client_ip is within rate limit.

        Returns:
            (allowed: bool, info: dict with limit details)
        """
        now = time.time()
        window_start = now - self.window_seconds

        with self.lock:
            timestamps = self.requests[client_ip]

            # Slide the window: remove timestamps outside current window
            while timestamps and timestamps[0] < window_start:
                timestamps.popleft()

            current_count = len(timestamps)

            if current_count >= self.max_requests:
                self.blocked_count += 1
                retry_after = int(timestamps[0] + self.window_seconds - now) + 1
                return False, {
                    "allowed": False,
                    "limit": self.max_requests,
                    "remaining": 0,
                    "retry_after_seconds": retry_after,
                    "message": f"Rate limit exceeded. Try again in {retry_after}s"
                }

            # Allow: record this request
            timestamps.append(now)
            return True, {
                "allowed": True,
                "limit": self.max_requests,
                "remaining": self.max_requests - current_count - 1,
                "retry_after_seconds": 0,
            }

    def reset(self, client_ip: str):
        """Reset rate limit for an IP (admin use)."""
        with self.lock:
            if client_ip in self.requests:
                del self.requests[client_ip]

    def stats(self) -> dict:
        return {
            "tracked_ips": len(self.requests),
            "total_blocked_requests": self.blocked_count,
            "max_requests_per_window": self.max_requests,
            "window_seconds": self.window_seconds,
        }
