# -*- coding: utf-8 -*-
"""Small thread-safe LRU/TTL cache for v0.8 resource, library and preview data."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict

_CACHE = OrderedDict()
_LOCK = threading.RLock()
_STATS = {"hits": 0, "misses": 0, "evictions": 0, "invalidations": 0}


def get(key, default=None):
    with _LOCK:
        item = _CACHE.get(key)
        if item is None:
            _STATS["misses"] += 1
            return default
        expires, value, size = item
        if expires and time.monotonic() > expires:
            _CACHE.pop(key, None)
            _STATS["misses"] += 1
            return default
        _CACHE.move_to_end(key)
        _STATS["hits"] += 1
        return value


def put(key, value, ttl_seconds=300.0, size_bytes=1):
    with _LOCK:
        _CACHE[key] = (time.monotonic() + ttl_seconds if ttl_seconds else 0.0, value, int(size_bytes))
        _CACHE.move_to_end(key)
        _trim()


def _trim(max_entries=256, max_bytes=32 * 1024 * 1024):
    total = sum(item[2] for item in _CACHE.values())
    while _CACHE and (len(_CACHE) > max_entries or total > max_bytes):
        _, (_, _, size) = _CACHE.popitem(last=False)
        total -= size
        _STATS["evictions"] += 1


def invalidate(prefix=None):
    with _LOCK:
        if prefix is None:
            count = len(_CACHE)
            _CACHE.clear()
        else:
            keys = [k for k in _CACHE if str(k).startswith(str(prefix))]
            count = len(keys)
            for key in keys:
                _CACHE.pop(key, None)
        _STATS["invalidations"] += count
        return count


def stats(detail="summary"):
    with _LOCK:
        entries = []
        total_bytes = 0
        for key, (expires, _, size) in _CACHE.items():
            total_bytes += size
            if detail == "full":
                entries.append({"key": str(key), "size": size,
                                "expires_in": round(max(0.0, expires - time.monotonic()), 2) if expires else None})
        out = {"entries": len(_CACHE), "total_bytes": total_bytes,
               "hits": _STATS["hits"], "misses": _STATS["misses"],
               "evictions": _STATS["evictions"], "invalidations": _STATS["invalidations"],
               "max_entries": 256, "max_bytes": 32 * 1024 * 1024}
        if detail == "full":
            out["items"] = entries[:100]
        return out


def handle(action, p, server):
    if action == "inspect_cache":
        return {"status": "success", **stats(p.get("detail", "summary"))}
    if action == "refresh_cache":
        prefix = p.get("prefix")
        count = invalidate(prefix)
        return {"status": "success", "invalidated": count, "prefix": prefix,
                "note": "Cached data is rebuilt lazily on the next request."}
    raise ValueError("Unknown cache action: " + action)
