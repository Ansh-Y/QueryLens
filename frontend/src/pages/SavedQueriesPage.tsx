import { Bookmark, ChevronLeft, ChevronRight, Edit3, Play, Plus, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { EmptyState } from "../components/common/EmptyState";
import {
  useCreateSavedQuery,
  useDeleteSavedQuery,
  useSavedQueries,
  useUpdateSavedQuery,
} from "../hooks/useQueryAnalysis";
import { ApiError } from "../services/apiClient";
import { useAuthStore, canWriteWorkspaceContent, resolveActiveWorkspaceRole } from "../stores/authStore";
import { useWorkspaceStore } from "../stores/workspaceStore";
import type { SavedQueryItem } from "../types/query";

function extractError(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return error instanceof Error ? error.message : "Operation failed";
}

export function SavedQueriesPage() {
  const navigate = useNavigate();
  const { setSql } = useWorkspaceStore();
  const { user, activeWorkspaceId } = useAuthStore();
  const canWrite = canWriteWorkspaceContent(resolveActiveWorkspaceRole(user, activeWorkspaceId));

  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const [showCreate, setShowCreate] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [sqlText, setSqlText] = useState("SELECT id, status, total_cents FROM orders LIMIT 25;");
  const [tagsText, setTagsText] = useState("orders, tuning");

  const [editing, setEditing] = useState<SavedQueryItem | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editSqlText, setEditSqlText] = useState("");

  const listQuery = useSavedQueries({ search: search || undefined, page, page_size: 12 });
  const createMut = useCreateSavedQuery();
  const updateMut = useUpdateSavedQuery();
  const deleteMut = useDeleteSavedQuery();

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    const tags = tagsText
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    createMut.mutate(
      {
        title,
        description: description || null,
        sql_text: sqlText,
        tags,
      },
      {
        onSuccess: () => {
          setTitle("");
          setDescription("");
          setShowCreate(false);
        },
      },
    );
  };

  const startEdit = (item: SavedQueryItem) => {
    setEditing(item);
    setEditTitle(item.title);
    setEditDescription(item.description ?? "");
    setEditSqlText(item.sql_text);
  };

  const handleSaveEdit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    updateMut.mutate(
      {
        id: editing.id,
        payload: {
          title: editTitle,
          description: editDescription,
          sql_text: editSqlText,
        },
      },
      {
        onSuccess: () => setEditing(null),
      },
    );
  };

  const data = listQuery.data;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">Saved Queries</h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Workspace-scoped validated SELECT templates with structural fingerprints and quick
            launch into the SQL editor.
          </p>
        </div>

        <button
          type="button"
          disabled={!canWrite}
          title={!canWrite ? "Viewer role is read-only" : undefined}
          onClick={() => setShowCreate((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>New Saved Query</span>
        </button>
      </div>

      {/* Create Form */}
      {showCreate && (
        <form
          onSubmit={handleCreate}
          className="space-y-3 rounded-lg border border-sky-500/30 bg-[var(--ql-surface)] p-4"
        >
          <div className="grid gap-3 md:grid-cols-2">
            <input
              required
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Query title (e.g. High-value paid orders)"
              className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
            />
            <input
              type="text"
              value={tagsText}
              onChange={(e) => setTagsText(e.target.value)}
              placeholder="Tags (comma separated)"
              className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
            />
          </div>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description or hypothesis"
            className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
          />
          <textarea
            required
            rows={4}
            value={sqlText}
            onChange={(e) => setSqlText(e.target.value)}
            className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-2.5 font-mono text-xs text-[var(--ql-text)]"
          />
          {createMut.isError && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2 text-xs text-rose-300">
              {extractError(createMut.error)}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded border border-[var(--ql-border)] px-3 py-1.5 text-xs"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={createMut.isPending}
              className="rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {createMut.isPending ? "Saving..." : "Save Query"}
            </button>
          </div>
        </form>
      )}

      {/* Search Bar */}
      <div className="relative">
        <Search className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-[var(--ql-text-muted)]" />
        <input
          type="text"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          placeholder="Search saved queries by title, description, or SQL..."
          className="w-full rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] py-2 pr-3 pl-9 text-xs text-[var(--ql-text)] placeholder:text-[var(--ql-text-muted)] focus:border-sky-500 focus:outline-none"
        />
      </div>

      {/* Inline Edit Drawer */}
      {editing && (
        <form
          onSubmit={handleSaveEdit}
          className="space-y-3 rounded-lg border border-amber-500/40 bg-[var(--ql-surface)] p-4"
        >
          <div className="text-xs font-semibold text-amber-300">Editing: {editing.title}</div>
          <input
            required
            type="text"
            value={editTitle}
            onChange={(e) => setEditTitle(e.target.value)}
            aria-label="Edit saved query title"
            className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
          />
          <input
            type="text"
            value={editDescription}
            onChange={(e) => setEditDescription(e.target.value)}
            placeholder="Description"
            className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
          />
          <textarea
            required
            rows={4}
            value={editSqlText}
            onChange={(e) => setEditSqlText(e.target.value)}
            aria-label="Edit saved query SQL"
            className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-2.5 font-mono text-xs text-[var(--ql-text)]"
          />
          {updateMut.isError && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2 text-xs text-rose-300">
              {extractError(updateMut.error)}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditing(null)}
              className="rounded border border-[var(--ql-border)] px-3 py-1.5 text-xs"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={updateMut.isPending}
              className="rounded bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {updateMut.isPending ? "Updating..." : "Update Query"}
            </button>
          </div>
        </form>
      )}

      {/* Results List */}
      {listQuery.isLoading ? (
        <div className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-8 text-center text-xs text-[var(--ql-text-muted)]">
          Loading saved queries...
        </div>
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          icon={Bookmark}
          title="No Saved Queries Yet"
          description="Save reusable SELECT templates inside your workspace for fast analysis and regression benchmarking."
          phaseLabel="Saved Queries"
        />
      ) : (
        <div className="space-y-3">
          {data.items.map((item) => (
            <div
              key={item.id}
              className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-[var(--ql-text)]">{item.title}</h2>
                  {item.description && (
                    <p className="mt-0.5 text-xs text-[var(--ql-text-muted)]">{item.description}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setSql(item.sql_text);
                      navigate("/workspace");
                    }}
                    className="inline-flex items-center gap-1 rounded border border-sky-500/40 bg-sky-500/10 px-2.5 py-1 text-[11px] font-medium text-sky-400 hover:bg-sky-500/20"
                  >
                    <Play className="h-3 w-3" />
                    <span>Open in Editor</span>
                  </button>
                  {canWrite && (
                    <>
                      <button
                        type="button"
                        onClick={() => startEdit(item)}
                        className="inline-flex items-center gap-1 rounded border border-[var(--ql-border)] px-2.5 py-1 text-[11px] hover:border-amber-500/50"
                      >
                        <Edit3 className="h-3 w-3" />
                        <span>Edit</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteMut.mutate(item.id)}
                        className="inline-flex items-center gap-1 rounded border border-rose-500/30 px-2.5 py-1 text-[11px] text-rose-400 hover:bg-rose-500/10"
                      >
                        <Trash2 className="h-3 w-3" />
                        <span>Delete</span>
                      </button>
                    </>
                  )}
                </div>
              </div>

              <pre className="mt-2.5 overflow-x-auto rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-2.5 font-mono text-[11px] text-[var(--ql-text)]">
                {item.sql_text}
              </pre>

              <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-[var(--ql-text-muted)]">
                {item.sql_fingerprint && (
                  <span className="font-mono">fp {item.sql_fingerprint.slice(0, 12)}</span>
                )}
                <span>· Updated {new Date(item.updated_at).toLocaleString()}</span>
                {item.tags.map((tag) => (
                  <span
                    key={tag}
                    className="rounded bg-[var(--ql-surface-elevated)] px-1.5 py-0.5 font-mono"
                  >
                    #{tag}
                  </span>
                ))}
              </div>
            </div>
          ))}

          <div className="flex items-center justify-between pt-2 text-xs text-[var(--ql-text-muted)]">
            <span>
              Page {data.page} of {data.total_pages} · {data.total_count} saved queries
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={data.page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="inline-flex items-center gap-1 rounded border border-[var(--ql-border)] px-2 py-1 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <button
                type="button"
                disabled={data.page >= data.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="inline-flex items-center gap-1 rounded border border-[var(--ql-border)] px-2 py-1 disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
