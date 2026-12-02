import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Shield, Trash2, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { StatusBadge } from "../components/common/StatusBadge";
import { formatApiErrorDetail } from "../services/apiClient";
import { fetchCurrentUser } from "../services/authApi";
import {
  deleteWorkspace,
  fetchWorkspaceMembers,
  inviteWorkspaceMember,
  removeWorkspaceMember,
  updateWorkspace,
  updateWorkspaceMemberRole,
} from "../services/workspacesApi";
import {
  canManageWorkspace,
  resolveActiveWorkspaceRole,
  useAuthStore,
} from "../stores/authStore";
import type { WorkspaceRole } from "../types/auth";

export function SettingsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, activeWorkspaceId, setUser, setActiveWorkspaceId } = useAuthStore();

  const activeWorkspace =
    user?.workspaces.find((w) => w.workspace_id === activeWorkspaceId) ?? user?.workspaces[0];
  const targetWsId = activeWorkspace?.workspace_id ?? "";
  const activeRole = resolveActiveWorkspaceRole(user, activeWorkspaceId);
  const canManage = canManageWorkspace(activeRole);
  const isOwner = activeRole === "owner";

  const [nameDraft, setNameDraft] = useState<{ wsId: string; value: string } | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<WorkspaceRole>("member");
  const [deleteDraft, setDeleteDraft] = useState<{ wsId: string; value: string } | null>(null);
  const [feedback, setFeedback] = useState<{ wsId: string; tone: "ok" | "err"; text: string } | null>(
    null,
  );

  const workspaceName =
    nameDraft?.wsId === targetWsId ? nameDraft.value : (activeWorkspace?.name ?? "");
  const deleteConfirm = deleteDraft?.wsId === targetWsId ? deleteDraft.value : "";
  const activeFeedback = feedback?.wsId === targetWsId ? feedback : null;

  const membersQuery = useQuery({
    queryKey: ["workspace-members", targetWsId],
    queryFn: () => fetchWorkspaceMembers(targetWsId),
    enabled: Boolean(targetWsId),
  });

  const syncUserProfile = async () => {
    const updatedUser = await fetchCurrentUser();
    setUser(updatedUser);
    await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
  };

  const renameMut = useMutation({
    mutationFn: (name: string) => updateWorkspace(targetWsId, { name }),
    onSuccess: async () => {
      await syncUserProfile();
      setNameDraft(null);
      setFeedback({ wsId: targetWsId, tone: "ok", text: "Workspace settings saved." });
    },
    onError: (err) =>
      setFeedback({ wsId: targetWsId, tone: "err", text: formatApiErrorDetail(err) }),
  });

  const inviteMut = useMutation({
    mutationFn: (payload: { email: string; role: WorkspaceRole }) =>
      inviteWorkspaceMember(targetWsId, payload),
    onSuccess: async () => {
      setInviteEmail("");
      await queryClient.invalidateQueries({ queryKey: ["workspace-members", targetWsId] });
      setFeedback({ wsId: targetWsId, tone: "ok", text: "Member added to workspace." });
    },
    onError: (err) =>
      setFeedback({ wsId: targetWsId, tone: "err", text: formatApiErrorDetail(err) }),
  });

  const roleMut = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: WorkspaceRole }) =>
      updateWorkspaceMemberRole(targetWsId, userId, { role }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["workspace-members", targetWsId] });
      await syncUserProfile();
      setFeedback({ wsId: targetWsId, tone: "ok", text: "Member role updated." });
    },
    onError: (err) =>
      setFeedback({ wsId: targetWsId, tone: "err", text: formatApiErrorDetail(err) }),
  });

  const removeMut = useMutation({
    mutationFn: (userId: string) => removeWorkspaceMember(targetWsId, userId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["workspace-members", targetWsId] });
      setFeedback({ wsId: targetWsId, tone: "ok", text: "Member removed from workspace." });
    },
    onError: (err) =>
      setFeedback({ wsId: targetWsId, tone: "err", text: formatApiErrorDetail(err) }),
  });

  const deleteMut = useMutation({
    mutationFn: () => deleteWorkspace(targetWsId),
    onSuccess: async () => {
      const updatedUser = await fetchCurrentUser();
      setUser(updatedUser);
      setActiveWorkspaceId(updatedUser.workspaces[0]?.workspace_id ?? null);
      await queryClient.invalidateQueries();
      navigate("/");
    },
    onError: (err) =>
      setFeedback({ wsId: targetWsId, tone: "err", text: formatApiErrorDetail(err) }),
  });

  const members = membersQuery.data?.items ?? [];
  const ownerCount = members.filter((m) => m.role === "owner").length;
  const assignableRoles: WorkspaceRole[] = isOwner
    ? ["owner", "admin", "member", "viewer"]
    : ["admin", "member", "viewer"];

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">
            Workspace Settings & RBAC
          </h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Manage workspace identity, role-based access permissions, and tenant isolation boundaries.
          </p>
        </div>
        {activeRole && (
          <StatusBadge tone={canManage ? "success" : "neutral"}>
            Your Role: {activeRole.toUpperCase()}
          </StatusBadge>
        )}
      </div>

      {activeFeedback && (
        <div
          role={activeFeedback.tone === "err" ? "alert" : "status"}
          className={`flex items-center gap-2 rounded-md border p-3 text-xs ${
            activeFeedback.tone === "err"
              ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
              : "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
          }`}
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{activeFeedback.text}</span>
        </div>
      )}

      {!canManage && (
        <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-300">
          Read-only settings view: only workspace Owners and Admins can rename this workspace or manage members.
        </div>
      )}

      {/* Workspace General Metadata */}
      <section className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-[var(--ql-text)]">
          <Shield className="h-4 w-4 text-sky-400" />
          <span>General Workspace Configuration</span>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canManage && workspaceName.trim().length >= 2) {
              renameMut.mutate(workspaceName.trim());
            }
          }}
          className="flex flex-wrap items-end gap-3"
        >
          <label className="min-w-[260px] flex-1 space-y-1 text-xs">
            <span className="text-[var(--ql-text-muted)]">Workspace Name</span>
            <input
              type="text"
              value={workspaceName}
              disabled={!canManage || renameMut.isPending}
              onChange={(e) => setNameDraft({ wsId: targetWsId, value: e.target.value })}
              className="w-full rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] px-3 py-1.5 text-xs text-[var(--ql-text)] disabled:opacity-60"
            />
          </label>
          <div className="space-y-1 text-xs">
            <span className="block text-[var(--ql-text-muted)]">Workspace ID (RLS Scope)</span>
            <code className="block rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--ql-text-muted)]">
              {targetWsId || "—"}
            </code>
          </div>
          {canManage && (
            <button
              type="submit"
              disabled={renameMut.isPending || workspaceName.trim().length < 2}
              className="rounded-md bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-60"
            >
              Save Changes
            </button>
          )}
        </form>
      </section>

      {/* Member Management & Invitations */}
      <section className="space-y-4 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-[var(--ql-text)]">
            <Users className="h-4 w-4 text-sky-400" />
            <span>Workspace Members ({members.length})</span>
          </div>
        </div>

        {canManage && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (inviteEmail.trim()) {
                inviteMut.mutate({ email: inviteEmail.trim(), role: inviteRole });
              }
            }}
            className="flex flex-wrap items-end gap-3 rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] p-3"
          >
            <label className="min-w-[220px] flex-1 space-y-1 text-xs">
              <span className="text-[var(--ql-text-muted)]">Add Registered User by Email</span>
              <input
                type="email"
                required
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="teammate@company.com"
                className="w-full rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface)] px-3 py-1.5 text-xs text-[var(--ql-text)]"
              />
            </label>
            <label className="w-36 space-y-1 text-xs">
              <span className="text-[var(--ql-text-muted)]">Role</span>
              <select
                aria-label="Invite Role"
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as WorkspaceRole)}
                className="w-full rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
              >
                {assignableRoles.map((r) => (
                  <option key={r} value={r}>
                    {r.toUpperCase()}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              disabled={inviteMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-md bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-60"
            >
              <UserPlus className="h-3.5 w-3.5" />
              <span>Add Member</span>
            </button>
          </form>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[var(--ql-border)] text-[11px] text-[var(--ql-text-muted)]">
              <tr>
                <th className="py-2 pr-3">Name</th>
                <th className="py-2 pr-3">Email</th>
                <th className="py-2 pr-3">Role</th>
                <th className="py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--ql-border)]">
              {members.map((m) => {
                const isLastOwner = m.role === "owner" && ownerCount <= 1;
                const canModifyRow = canManage && (isOwner || m.role !== "owner");
                return (
                  <tr key={m.id}>
                    <td className="py-2.5 pr-3 font-medium text-[var(--ql-text)]">
                      {m.full_name}
                      {m.user_id === user?.id && (
                        <span className="ml-2 font-mono text-[10px] text-sky-400">(you)</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 font-mono text-[11px] text-[var(--ql-text-muted)]">
                      {m.email}
                    </td>
                    <td className="py-2.5 pr-3">
                      {canModifyRow ? (
                        <select
                          aria-label={`Role for ${m.email}`}
                          value={m.role}
                          disabled={roleMut.isPending || isLastOwner}
                          onChange={(e) =>
                            roleMut.mutate({
                              userId: m.user_id,
                              role: e.target.value as WorkspaceRole,
                            })
                          }
                          className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2 py-1 text-xs text-[var(--ql-text)] disabled:opacity-60"
                        >
                          {assignableRoles.map((r) => (
                            <option key={r} value={r}>
                              {r.toUpperCase()}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <StatusBadge tone={m.role === "owner" ? "success" : "neutral"}>
                          {m.role.toUpperCase()}
                        </StatusBadge>
                      )}
                    </td>
                    <td className="py-2.5 text-right">
                      {canModifyRow && !isLastOwner ? (
                        <button
                          type="button"
                          onClick={() => removeMut.mutate(m.user_id)}
                          disabled={removeMut.isPending}
                          className="inline-flex items-center gap-1 rounded border border-rose-500/30 px-2 py-1 text-[11px] text-rose-400 hover:bg-rose-500/10 disabled:opacity-50"
                        >
                          <Trash2 className="h-3 w-3" />
                          <span>Remove</span>
                        </button>
                      ) : (
                        <span className="font-mono text-[10px] text-[var(--ql-text-muted)]">
                          {isLastOwner ? "Protected Owner" : "Read-only"}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {isOwner && user && user.workspaces.length > 1 && (
        <section className="space-y-3 rounded-lg border border-rose-500/30 bg-rose-500/5 p-4">
          <h2 className="text-sm font-semibold text-rose-300">Danger Zone</h2>
          <p className="text-xs text-[var(--ql-text-muted)]">
            Deleting <strong className="text-[var(--ql-text)]">{activeWorkspace?.name}</strong> permanently removes all workspace query runs, plans, saved queries, and benchmarks.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={deleteConfirm}
              onChange={(e) => setDeleteDraft({ wsId: targetWsId, value: e.target.value })}
              placeholder={`Type "${activeWorkspace?.name}" to confirm`}
              className="w-64 rounded-md border border-rose-500/30 bg-[var(--ql-bg)] px-3 py-1.5 text-xs text-[var(--ql-text)]"
            />
            <button
              type="button"
              disabled={deleteMut.isPending || deleteConfirm !== activeWorkspace?.name}
              onClick={() => deleteMut.mutate()}
              className="rounded-md bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Delete Workspace
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
