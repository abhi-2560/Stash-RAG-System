import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Centered message for empty pages, missing access, and failures to load. */
export function Message({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-4 py-20 text-center">
      <h1 className="text-lg font-semibold text-balance">{title}</h1>
      {children && <p className="text-muted-foreground text-pretty">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function LoadError({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <div role="alert">
      <Message
        title={error.message}
        action={
          <Button variant="outline" onClick={retry}>
            Try again
          </Button>
        }
      />
    </div>
  );
}

export function InlineError({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p role="alert" className={cn("text-destructive text-sm", className)}>
      {children}
    </p>
  );
}
