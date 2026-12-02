"""Workspace-isolated Trie for O(L) SQL keyword, table, and column prefix autocomplete.

Time Complexity (where L = token/prefix length, M = matching entries in prefix subtree):
    - insert(token, ...): O(L)
    - search(token, workspace_id): O(L)
    - suggest(prefix, workspace_id, limit): O(L + M log M)

Space Complexity:
    - O(total characters across unique tokens stored).
"""

from dataclasses import dataclass, field
from typing import Literal

SuggestionKind = Literal["keyword", "function", "table", "column", "saved_query"]

_WORKSPACE_SCOPED_KINDS: frozenset[str] = frozenset({"table", "column", "saved_query"})

DEFAULT_SQL_KEYWORDS: tuple[str, ...] = (
    "SELECT",
    "FROM",
    "WHERE",
    "JOIN",
    "INNER JOIN",
    "LEFT JOIN",
    "RIGHT JOIN",
    "FULL JOIN",
    "CROSS JOIN",
    "ON",
    "AND",
    "OR",
    "NOT",
    "IN",
    "EXISTS",
    "BETWEEN",
    "LIKE",
    "ILIKE",
    "IS NULL",
    "IS NOT NULL",
    "GROUP BY",
    "HAVING",
    "ORDER BY",
    "ASC",
    "DESC",
    "NULLS FIRST",
    "NULLS LAST",
    "LIMIT",
    "OFFSET",
    "DISTINCT",
    "WITH",
    "AS",
    "CASE",
    "WHEN",
    "THEN",
    "ELSE",
    "END",
    "UNION",
    "UNION ALL",
    "INTERSECT",
    "EXCEPT",
    "EXPLAIN",
    "COUNT",
    "SUM",
    "AVG",
    "MIN",
    "MAX",
    "COALESCE",
    "NULLIF",
    "GREATEST",
    "LEAST",
)


@dataclass(frozen=True)
class AutocompleteSuggestion:
    """Typed prefix suggestion item scoped safely to a workspace when database-derived."""

    token: str
    kind: SuggestionKind
    workspace_id: str | None = None
    detail: str | None = None
    weight: int = 0


@dataclass
class _TrieNode:
    children: dict[str, "_TrieNode"] = field(default_factory=dict)
    entries: dict[tuple[str, SuggestionKind, str | None], AutocompleteSuggestion] = (
        field(default_factory=dict)
    )


class SQLAutocompleteTrie:
    """Case-insensitive Trie enforcing strict workspace boundaries for schema objects."""

    def __init__(self, *, include_default_keywords: bool = False) -> None:
        self._root = _TrieNode()
        self._size = 0
        if include_default_keywords:
            for kw in DEFAULT_SQL_KEYWORDS:
                kind: SuggestionKind = (
                    "function"
                    if kw
                    in {
                        "COUNT",
                        "SUM",
                        "AVG",
                        "MIN",
                        "MAX",
                        "COALESCE",
                        "NULLIF",
                        "GREATEST",
                        "LEAST",
                    }
                    else "keyword"
                )
                self.insert(kw, kind=kind, workspace_id=None, weight=10)

    @property
    def size(self) -> int:
        return self._size

    @staticmethod
    def _normalize(token: str) -> str:
        return " ".join(token.strip().split()).lower()

    @staticmethod
    def _is_visible(entry: AutocompleteSuggestion, workspace_id: str | None) -> bool:
        # Global language keywords/functions are always visible; workspace schema objects
        # are ONLY visible to callers holding the exact matching workspace_id.
        if entry.workspace_id is None:
            return True
        return workspace_id is not None and entry.workspace_id == workspace_id

    def insert(
        self,
        token: str,
        *,
        kind: SuggestionKind = "keyword",
        workspace_id: str | None = None,
        detail: str | None = None,
        weight: int = 50,
    ) -> None:
        """Insert a token into the Trie in O(L) time, requiring workspace_id for schema objects."""
        clean_display = " ".join(token.strip().split())
        if not clean_display:
            raise ValueError("Cannot insert empty token into SQLAutocompleteTrie.")
        if kind in _WORKSPACE_SCOPED_KINDS and (
            workspace_id is None or not workspace_id.strip()
        ):
            raise ValueError(
                f"Suggestion kind '{kind}' must specify a non-empty workspace_id for isolation."
            )

        norm_key = clean_display.lower()
        node = self._root
        for ch in norm_key:
            node = node.children.setdefault(ch, _TrieNode())

        entry_key = (norm_key, kind, workspace_id)
        if entry_key not in node.entries:
            self._size += 1
        node.entries[entry_key] = AutocompleteSuggestion(
            token=clean_display,
            kind=kind,
            workspace_id=workspace_id,
            detail=detail,
            weight=weight,
        )

    def search(
        self,
        token: str,
        *,
        workspace_id: str | None = None,
    ) -> list[AutocompleteSuggestion]:
        """Exact case-normalized lookup in O(L) time, filtering unauthorized workspaces."""
        norm_key = self._normalize(token)
        if not norm_key:
            return []
        node = self._root
        for ch in norm_key:
            child = node.children.get(ch)
            if child is None:
                return []
            node = child
        return [
            entry
            for entry in node.entries.values()
            if self._is_visible(entry, workspace_id)
        ]

    def suggest(
        self,
        prefix: str,
        *,
        workspace_id: str | None = None,
        limit: int = 15,
    ) -> list[AutocompleteSuggestion]:
        """Return up to `limit` case-normalized prefix suggestions authorized for `workspace_id`."""
        if limit <= 0:
            return []
        norm_prefix = self._normalize(prefix)
        node = self._root
        for ch in norm_prefix:
            child = node.children.get(ch)
            if child is None:
                return []
            node = child

        matches: list[AutocompleteSuggestion] = []
        stack: list[_TrieNode] = [node]
        while stack:
            current = stack.pop()
            for entry in current.entries.values():
                if self._is_visible(entry, workspace_id):
                    matches.append(entry)
            stack.extend(current.children.values())

        matches.sort(
            key=lambda item: (
                -item.weight,
                0 if item.kind == "table" else 1 if item.kind == "column" else 2,
                len(item.token),
                item.token.lower(),
            )
        )
        return matches[:limit]

    def clear_workspace(self, workspace_id: str) -> int:
        """Remove all entries belonging to a specific workspace without disturbing global keywords."""
        removed = 0
        stack: list[_TrieNode] = [self._root]
        while stack:
            node = stack.pop()
            to_delete = [
                k
                for k, entry in node.entries.items()
                if entry.workspace_id == workspace_id
            ]
            for k in to_delete:
                del node.entries[k]
                removed += 1
                self._size = max(0, self._size - 1)
            stack.extend(node.children.values())
        return removed
