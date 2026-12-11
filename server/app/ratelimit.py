import time
from collections import defaultdict, deque
from fastapi import HTTPException

class RateLimiter:
    """Sliding-window limiter, in memory. Use Redis if you run several server instances."""
    def __init__(self):
        self.hits = defaultdict(deque)

    def check(self, key: str, limit: int, window: int):
        t = time.monotonic()
        q = self.hits[key]
        while q and q[0] <= t - window:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "Too many requests, try later")
        q.append(t)

limiter = RateLimiter()
