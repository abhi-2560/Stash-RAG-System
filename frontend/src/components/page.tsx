import { ChevronRight, type LucideIcon } from "lucide-react";
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { Skeleton } from "@/components/ui/skeleton";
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
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
      <div className="min-w-0">
        <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight wrap-anywhere">
          {title}
        </h1>
        <p className="text-muted-foreground mt-1.5 max-w-2xl text-[0.9375rem] text-pretty">
          {description}
        </p>
      </div>
      {action && <div className="flex flex-wrap gap-2">{action}</div>}
    </div>
  );
}

export function Page({ className, ...props }: ComponentProps<"main">) {
  return (
    <main
      className={cn("mx-auto max-w-5xl space-y-6 px-4 py-8 sm:px-8 sm:py-10", className)}
      {...props}
    />
  );
}

export function Card({ className, ...props }: ComponentProps<"div">) {
  return (
    <div className={cn("bg-card rounded-xl border p-5 shadow-xs sm:p-6", className)} {...props} />
  );
}

/** A card's title, with a short explanation and a way onwards. */
export function SectionHeader({
  id,
  title,
  description,
  action,
}: {
  id?: string;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <h2 id={id} className="font-semibold tracking-tight">
          {title}
        </h2>
        {description && (
          <p className="text-muted-foreground mt-1 text-sm text-pretty">{description}</p>
        )}
      </div>
      {action}
    </div>
  );
}

/** "See all" and friends. */
export function MoreLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className="text-primary focus-visible:ring-ring group inline-flex shrink-0 items-center gap-0.5 rounded-sm text-sm font-medium outline-none hover:underline focus-visible:ring-2"
    >
      {children}
      <ChevronRight
        aria-hidden
        className="size-4 transition-transform group-hover:translate-x-0.5"
      />
    </Link>
  );
}

/** Figures that belong together share one panel, divided by hairlines. */
export function StatGrid({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      className={cn("bg-border grid gap-px overflow-hidden rounded-xl border shadow-xs", className)}
      {...props}
    />
  );
}

export const statCell =
  "bg-card focus-visible:ring-ring block min-w-0 p-4 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset sm:p-5";
export const statLink = `${statCell} hover:bg-accent/60 transition-colors`;

export function StatValue({
  label,
  value,
  icon: Icon,
}: {
  label: string;
  value?: ReactNode;
  icon?: LucideIcon;
}) {
  return (
    <>
      <span className="text-muted-foreground flex items-center justify-between gap-2 text-sm">
        {label}
        {Icon && <Icon aria-hidden className="size-4 shrink-0 opacity-70" />}
      </span>
      {value === undefined ? (
        <Skeleton className="mt-2 h-8 w-12" />
      ) : (
        <span className="mt-1.5 block text-[1.75rem] leading-8 font-semibold tracking-tight tabular-nums">
          {value}
        </span>
      )}
    </>
  );
}

export function Stat({ href, ...props }: ComponentProps<typeof StatValue> & { href: string }) {
  return (
    <Link href={href} className={statLink}>
      <StatValue {...props} />
    </Link>
  );
}

/** A person's initials. Decoration: their name or email is always written beside it. */
export function Avatar({ name }: { name: string }) {
  const parts = name.split("@")[0].split(/[\s._+-]+/);
  return (
    <span
      aria-hidden
      className="bg-secondary text-secondary-foreground flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold uppercase"
    >
      {parts
        .slice(0, 2)
        .map((part) => part[0])
        .join("")}
    </span>
  );
}

const TONES = {
  good: "bg-primary/10 text-primary ring-primary/20",
  busy: "bg-highlight/35 text-foreground ring-highlight-foreground/15",
  bad: "bg-destructive/10 text-destructive ring-destructive/20",
  quiet: "bg-muted text-muted-foreground ring-border",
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
        "inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        TONES[tone],
      )}
    >
      <span aria-hidden className="size-1.5 rounded-full bg-current opacity-70" />
      {label}
    </span>
  );
}
