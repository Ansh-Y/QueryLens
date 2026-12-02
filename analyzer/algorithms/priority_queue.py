"""Custom indexed binary min-heap providing O(log N) insertion, updates, and extraction.

Time Complexity:
    - peek(): O(1)
    - push_or_update(key, priority, value): O(log N)
    - replace_min(key, priority, value): O(log N)
    - pop(): O(log N)
    - remove(key): O(log N)

Space Complexity:
    - O(N) for heap array and key->index lookup table.
"""

from dataclasses import dataclass
from typing import Any, Generic, TypeVar

T = TypeVar("T")


@dataclass
class _HeapEntry(Generic[T]):
    priority: Any
    key: str
    value: T


class IndexedMinHeap(Generic[T]):
    """Binary min-heap paired with a hash map so keyed updates stay O(log N) without stale entries."""

    def __init__(self) -> None:
        self._heap: list[_HeapEntry[T]] = []
        self._pos: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._heap)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self._pos

    def peek(self) -> tuple[Any, str, T] | None:
        """Inspect minimum-priority entry in O(1) without removing it."""
        if not self._heap:
            return None
        top = self._heap[0]
        return top.priority, top.key, top.value

    def get(self, key: str) -> T | None:
        """Return value stored for key in O(1) time, or None."""
        idx = self._pos.get(key)
        if idx is None:
            return None
        return self._heap[idx].value

    def _swap(self, i: int, j: int) -> None:
        self._heap[i], self._heap[j] = self._heap[j], self._heap[i]
        self._pos[self._heap[i].key] = i
        self._pos[self._heap[j].key] = j

    def _sift_up(self, idx: int) -> None:
        while idx > 0:
            parent = (idx - 1) // 2
            if self._heap[idx].priority < self._heap[parent].priority:
                self._swap(idx, parent)
                idx = parent
            else:
                break

    def _sift_down(self, idx: int) -> None:
        n = len(self._heap)
        while True:
            left = 2 * idx + 1
            right = left + 1
            smallest = idx
            if left < n and self._heap[left].priority < self._heap[smallest].priority:
                smallest = left
            if right < n and self._heap[right].priority < self._heap[smallest].priority:
                smallest = right
            if smallest == idx:
                break
            self._swap(idx, smallest)
            idx = smallest

    def push_or_update(self, key: str, priority: Any, value: T) -> None:
        """Insert a new keyed entry or update priority/value in O(log N) time."""
        existing_idx = self._pos.get(key)
        if existing_idx is not None:
            old_priority = self._heap[existing_idx].priority
            self._heap[existing_idx].priority = priority
            self._heap[existing_idx].value = value
            if priority < old_priority:
                self._sift_up(existing_idx)
            elif priority > old_priority:
                self._sift_down(existing_idx)
            return

        new_idx = len(self._heap)
        self._heap.append(_HeapEntry(priority=priority, key=key, value=value))
        self._pos[key] = new_idx
        self._sift_up(new_idx)

    def replace_min(self, key: str, priority: Any, value: T) -> tuple[Any, str, T]:
        """Evict the minimum root and insert a new entry in a single O(log N) sift-down."""
        if not self._heap:
            raise IndexError("Cannot replace_min on an empty IndexedMinHeap.")
        if key in self._pos:
            raise ValueError(
                f"Key '{key}' already exists in heap; use push_or_update instead."
            )

        evicted = self._heap[0]
        del self._pos[evicted.key]
        self._heap[0] = _HeapEntry(priority=priority, key=key, value=value)
        self._pos[key] = 0
        self._sift_down(0)
        return evicted.priority, evicted.key, evicted.value

    def pop(self) -> tuple[Any, str, T]:
        """Pop and return the minimum entry in O(log N) time."""
        if not self._heap:
            raise IndexError("Cannot pop from an empty IndexedMinHeap.")
        top = self._heap[0]
        del self._pos[top.key]
        last = self._heap.pop()
        if self._heap:
            self._heap[0] = last
            self._pos[last.key] = 0
            self._sift_down(0)
        return top.priority, top.key, top.value

    def remove(self, key: str) -> bool:
        """Remove an arbitrary key from the heap in O(log N) time."""
        idx = self._pos.pop(key, None)
        if idx is None:
            return False
        last = self._heap.pop()
        if idx < len(self._heap):
            removed_priority = (
                self._heap[idx].priority if idx < len(self._heap) else last.priority
            )
            self._heap[idx] = last
            self._pos[last.key] = idx
            if last.priority < removed_priority:
                self._sift_up(idx)
            else:
                self._sift_down(idx)
        return True

    def items(self) -> list[T]:
        """Return stored values in current heap array order in O(N) time."""
        return [entry.value for entry in self._heap]
