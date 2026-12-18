from __future__ import annotations

from collections import OrderedDict


class UpdateDedupe:
    def __init__(self, max_size: int = 10_000) -> None:
        self._seen: OrderedDict[int, None] = OrderedDict()
        self._in_flight: set[int] = set()
        self._max_size = max_size

    def begin(self, update_id: int) -> bool:
        if update_id in self._seen or update_id in self._in_flight:
            return False
        self._in_flight.add(update_id)
        return True

    def commit(self, update_id: int) -> None:
        self._in_flight.discard(update_id)
        self._seen[update_id] = None
        self._seen.move_to_end(update_id)
        while len(self._seen) > self._max_size:
            self._seen.popitem(last=False)

    def release(self, update_id: int) -> None:
        self._in_flight.discard(update_id)