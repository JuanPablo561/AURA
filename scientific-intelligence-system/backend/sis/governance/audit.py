"""Append-only, hash-chained audit log stored as JSON Lines.

Each event stores the hash of the previous one, so edits or deletions inside the file are
detectable with ``verify()``. Limitation: someone with write access to the file can still
truncate its tail or rewrite the whole chain; external anchoring is a Phase 7 item.
"""

import hashlib
import json
import threading
from pathlib import Path

from sis.contracts import AuditEvent


def _event_hash(event: AuditEvent) -> str:
    payload = event.model_dump(mode="json", exclude={"hash"})
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        events = self.read()
        self._last_hash = events[-1].hash if events else ""

    def record(self, event: AuditEvent) -> AuditEvent:
        with self._lock:
            chained = event.model_copy(update={"prev_hash": self._last_hash, "hash": ""})
            chained = chained.model_copy(update={"hash": _event_hash(chained)})
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(chained.model_dump_json() + "\n")
            self._last_hash = chained.hash
            return chained

    def read(self, limit: int | None = None) -> list[AuditEvent]:
        if not self._path.exists():
            return []
        lines = [ln for ln in self._path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if limit is not None:
            lines = lines[-limit:]
        return [AuditEvent.model_validate_json(line) for line in lines]

    def verify(self) -> tuple[bool, int, int | None]:
        """Return (intact, events_checked, index_of_first_broken_event)."""
        prev = ""
        events = self.read()
        for index, event in enumerate(events):
            if event.prev_hash != prev or event.hash != _event_hash(event):
                return False, len(events), index
            prev = event.hash
        return True, len(events), None
