import type { LucideIcon } from "lucide-react";

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description: string;
  phaseLabel?: string;
}

export function EmptyState({ icon: Icon, title, description, phaseLabel }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[var(--ql-border)] bg-[var(--ql-surface)] px-6 py-12 text-center">
      <div className="mb-3 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] p-2.5 text-sky-400">
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="text-sm font-semibold text-[var(--ql-text)]">{title}</h3>
      <p className="mt-1.5 max-w-md text-xs leading-relaxed text-[var(--ql-text-muted)]">
        {description}
      </p>
      {phaseLabel && (
        <span className="mt-3 rounded border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2 py-0.5 font-mono text-[11px] text-[var(--ql-text-muted)]">
          {phaseLabel}
        </span>
      )}
    </div>
  );
}
