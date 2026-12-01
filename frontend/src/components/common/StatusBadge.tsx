import type { ReactNode } from "react";
import { cn } from "../../utils/cn";

interface StatusBadgeProps {
  tone: "success" | "warning" | "danger" | "neutral";
  children: ReactNode;
}

const TONE_CLASSES: Record<StatusBadgeProps["tone"], string> = {
  success: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  warning: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400",
  danger: "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400",
  neutral: "border-slate-500/30 bg-slate-500/10 text-slate-600 dark:text-slate-300",
};

export function StatusBadge({ tone, children }: StatusBadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium",
        TONE_CLASSES[tone],
      )}
    >
      {children}
    </span>
  );
}
