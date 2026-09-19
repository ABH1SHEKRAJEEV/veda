"""
Thread‑safe, TTL‑based in‑memory cache for immutable reference data.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


class ReferenceCache:
    def __init__(self, default_ttl_seconds: int = 3600) -> None:
        self._default_ttl = default_ttl_seconds
        self._store: Dict[str, tuple[Any, float]] = {}
        self._loaders: Dict[str, Callable[[], Any]] = {}
        self._lock = threading.RLock()

    def register_loader(self, key: str, loader: Callable[[], Any]) -> None:
        with self._lock:
            self._loaders[key] = loader
            logger.debug("Registered loader for reference key %s", key)

    def get(self, key: str, ttl_seconds: Optional[int] = None) -> Any:
        now = time.time()
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl

        entry = self._store.get(key)
        if entry is not None:
            value, expiry = entry
            if now < expiry:
                logger.debug("Cache hit for %s", key, extra={"cache_key": key})
                return value

        with self._lock:
            entry = self._store.get(key)
            if entry is not None:
                value, expiry = entry
                if now < expiry:
                    logger.debug("Cache hit (locked) for %s", key, extra={"cache_key": key})
                    return value

            loader = self._loaders.get(key)
            if loader is None:
                raise KeyError(f"No loader registered for reference key '{key}'")

            logger.info("Loading reference data for %s", key, extra={"cache_key": key})
            try:
                fresh_value = loader()
            except Exception:
                logger.exception("Failed to load reference data for %s", key, extra={"cache_key": key})
                raise

            expiry = now + ttl
            self._store[key] = (fresh_value, expiry)
            logger.debug("Cached %s until %s", key, expiry, extra={"cache_key": key, "expiry": expiry})
            return fresh_value

    def invalidate(self, key: str) -> None:
        with self._lock:
            if key in self._store:
                del self._store[key]
                logger.info("Invalidated cache entry %s", key, extra={"cache_key": key})

    def invalidate_all(self) -> None:
        with self._lock:
            cleared = len(self._store)
            self._store.clear()
            logger.info("Invalidated all cache entries (count=%d)", cleared)

# Canonical keys
    STAR_ALLELE_REFERENCE = "star_allele_reference"
    ENZYME_INTERACTION_REFERENCE = "enzyme_interaction_reference"
    CPIC_GUIDELINE = "cpic_guideline"
    ANCESTRY_ALLELE_FREQUENCY = "ancestry_allele_frequency"
    WARFARIN_DOSING_TABLE = "warfarin_dosing_table"

    def star_alleles(self, ttl_seconds: Optional[int] = None) -> Any:
        return self.get(self.STAR_ALLELE_REFERENCE, ttl_seconds)

    def enzyme_interactions(self, ttl_seconds: Optional[int] = None) -> Any:
        return self.get(self.ENZYME_INTERACTION_REFERENCE, ttl_seconds)

    def cpic_guidelines(self, ttl_seconds: Optional[int] = None) -> Any:
        return self.get(self.CPIC_GUIDELINE, ttl_seconds)

    def ancestry_frequencies(self, ttl_seconds: Optional[int] = None) -> Any:
        return self.get(self.ANCESTRY_ALLELE_FREQUENCY, ttl_seconds)

    def warfarin_dosing(self, ttl_seconds: Optional[int] = None) -> Any:
        return self.get(self.WARFARIN_DOSING_TABLE, ttl_seconds)


reference_cache = ReferenceCache(default_ttl_seconds=3600)

def invalidate_all() -> None:
    reference_cache.invalidate_all()


def invalidate(key: str) -> None:
    reference_cache.invalidate(key)