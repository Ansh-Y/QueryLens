"""Custom O(1) LRU Cache implemented with a Hash Map and Doubly Linked List.

Time Complexity:
    - get(key): O(1) average
    - put(key, value): O(1) average
    - delete(key): O(1) average
    - clear(): O(1)

Space Complexity:
    - O(capacity) for bounded key-node map and doubly linked list nodes.
"""

from dataclasses import dataclass
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


@dataclass
class _LRUNode(Generic[K, V]):
    """Doubly linked list node storing key, cached value, and neighbor pointers."""

    key: K | None = None
    value: V | None = None
    prev: "_LRUNode[K, V] | None" = None
    next: "_LRUNode[K, V] | None" = None


class LRUCache(Generic[K, V]):
    """Bounded Least-Recently-Used cache backed by a dict and sentinel doubly linked list."""

    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError("LRUCache capacity must be a positive integer.")
        self._capacity = capacity
        self._nodes: dict[K, _LRUNode[K, V]] = {}
        self._head: _LRUNode[K, V] = _LRUNode()
        self._tail: _LRUNode[K, V] = _LRUNode()
        self._head.next = self._tail
        self._tail.prev = self._head
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def hits(self) -> int:
        return self._hits

    @property
    def misses(self) -> int:
        return self._misses

    @property
    def evictions(self) -> int:
        return self._evictions

    @property
    def hit_rate(self) -> float:
        total = self._hits + self._misses
        return round(self._hits / total, 4) if total > 0 else 0.0

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, key: object) -> bool:
        return key in self._nodes

    def _detach(self, node: _LRUNode[K, V]) -> None:
        prev_node = node.prev
        next_node = node.next
        if prev_node is not None:
            prev_node.next = next_node
        if next_node is not None:
            next_node.prev = prev_node
        node.prev = None
        node.next = None

    def _append_mru(self, node: _LRUNode[K, V]) -> None:
        prev_tail = self._tail.prev
        assert prev_tail is not None
        prev_tail.next = node
        node.prev = prev_tail
        node.next = self._tail
        self._tail.prev = node

    def get(self, key: K) -> V | None:
        """Retrieve value by key in O(1) time and promote entry to most-recently-used."""
        node = self._nodes.get(key)
        if node is None:
            self._misses += 1
            return None
        self._hits += 1
        self._detach(node)
        self._append_mru(node)
        return node.value

    def put(self, key: K, value: V) -> K | None:
        """Insert or update key in O(1) time; returns evicted key if capacity exceeded."""
        existing = self._nodes.get(key)
        if existing is not None:
            existing.value = value
            self._detach(existing)
            self._append_mru(existing)
            return None

        node = _LRUNode(key=key, value=value)
        self._nodes[key] = node
        self._append_mru(node)

        evicted_key: K | None = None
        if len(self._nodes) > self._capacity:
            lru_node = self._head.next
            if (
                lru_node is not None
                and lru_node is not self._tail
                and lru_node.key is not None
            ):
                evicted_key = lru_node.key
                self._detach(lru_node)
                del self._nodes[evicted_key]
                self._evictions += 1

        return evicted_key

    def delete(self, key: K) -> bool:
        """Remove key from cache in O(1) time; returns True if key existed."""
        node = self._nodes.pop(key, None)
        if node is None:
            return False
        self._detach(node)
        return True

    def clear(self) -> None:
        """Remove all cached entries and reset pointers in O(1) time."""
        self._nodes.clear()
        self._head.next = self._tail
        self._tail.prev = self._head

    def keys_mru_to_lru(self) -> list[K]:
        """Return active keys ordered from most-recently-used to least-recently-used."""
        keys: list[K] = []
        cursor = self._tail.prev
        while cursor is not None and cursor is not self._head:
            if cursor.key is not None:
                keys.append(cursor.key)
            cursor = cursor.prev
        return keys
