import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

/** Every page starts the same way: what it is, what it's for, and its main action. */
export function PageHeader({
  title,
  description,
  action,
}: {
  title: ReactNode;
  description: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight wrap-anywhere">{title}</h1>
        <p className="text-muted-foreground mt-1 text-sm text-pretty">{description}</p>
      </div>
      {action && <div className="flex flex-wrap gap-2">{action}</div>}
    </div>
  );
}

export function Page({ className, ...props }: ComponentProps<"main">) {
  return (
    <main className={cn("mx-auto max-w-5xl space-y-6 px-4 py-8 sm:px-8", className)} {...props} />
  );
}

export function Card({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("bg-card rounded-xl border p-5", className)} {...props} />;
}

const TONES = {
  good: "bg-primary/10 text-primary",
  busy: "bg-highlight/40 text-foreground",
  bad: "bg-destructive/10 text-destructive",
  quiet: "bg-muted text-muted-foreground",
};

const STATUSES = {
  ready: ["Ready", "good"],
  active: ["Active", "good"],
  pending: ["Waiting", "busy"],
  processing: ["Processing", "busy"],
  invited: ["Invited", "busy"],
  failed: ["Failed", "bad"],
  answered: ["Answered", "good"],
  helpful: ["Helpful", "good"],
  notHelpful: ["Not helpful", "bad"],
  noAnswer: ["No answer found", "busy"],
  suspended: ["Suspended", "bad"],
  disabled: ["Disabled", "quiet"],
  expired: ["Expired", "quiet"],
} as const;

/** A status looks the same wherever it appears. */
export function StatusBadge({ status }: { status: keyof typeof STATUSES }) {
  const [label, tone] = STATUSES[status];
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-xs font-medium",
        TONES[tone],
      )}
    >
      {label}
    </span>
  );
}
