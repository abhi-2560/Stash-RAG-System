"use client";

import { CircleAlert, LoaderCircle, Lock, TriangleAlert, type LucideIcon } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

/** Centered message for empty pages, missing access, and failures to load. */
export function Message({
  title,
  children,
  action,
  as: Heading = "h1",
  icon: Icon = Lock,
}: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  /** "h2" when the page already has its own title above the message. */
  as?: "h1" | "h2";
}) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center px-4 py-16 text-center">
      <IconTile icon={Icon} />
      <Heading className="mt-4 text-lg font-semibold tracking-tight text-balance">{title}</Heading>
      {children && (
        <p className="text-muted-foreground mt-1.5 text-[0.9375rem] text-pretty">{children}</p>
      )}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function IconTile({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span className="bg-card text-primary flex size-12 shrink-0 items-center justify-center rounded-xl border shadow-sm">
      <Icon aria-hidden className="size-5" />
    </span>
  );
}

/** Nothing to list yet, said inside the place where the list will be. */
export function EmptyState({ icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-10 text-center">
      <IconTile icon={icon} />
      <p className="text-muted-foreground max-w-sm text-sm text-pretty">{children}</p>
    </div>
  );
}

/** The way out of a page that isn't for this person, or isn't there. */
export function DashboardLink() {
  return (
    <Button asChild variant="outline">
      <Link href="/start">Go to my dashboard</Link>
    </Button>
  );
}

/** Appears after a moment, so that fast loads don't flicker. */
export function Loading() {
  return (
    <div
      role="status"
      className="text-muted-foreground animate-in fade-in fill-mode-backwards flex items-center justify-center gap-2 py-20 delay-300"
    >
      <LoaderCircle className="size-4 motion-safe:animate-spin" />
      Loading
    </div>
  );
}

export function LoadError({ error, retry }: { error: Error; retry: () => void }) {
  const status = error instanceof ApiError ? error.status : 0;
  return (
    <main role="alert">
      <Message
        icon={TriangleAlert}
        title={error.message}
        action={
          status === 401 ? (
            <Button asChild>
              <SignInLink />
            </Button>
          ) : status === 403 || status === 404 ? (
            <GoToStart /> // trying again wouldn't change the answer
          ) : (
            <Button variant="outline" onClick={retry}>
              Try again
            </Button>
          )
        }
      />
    </main>
  );
}

/** Forgets what we know about this person's access, which turned out to be wrong. Otherwise
 * the start page could send them straight back here. */
function GoToStart() {
  const router = useRouter();
  const queries = useQueryClient();
  return (
    <Button
      variant="outline"
      onClick={() => {
        void queries.resetQueries({ queryKey: keys.me });
        router.push("/start");
      }}
    >
      Go to the start page
    </Button>
  );
}

/** Comes back to this page afterwards. A full page load, so that Clerk starts over too. */
function SignInLink(props: { className?: string }) {
  const pathname = usePathname();
  return (
    <a href={`/sign-in?redirect_url=${encodeURIComponent(pathname)}`} {...props}>
      Sign in
    </a>
  );
}

export function InlineError({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p role="alert" className={cn("text-destructive flex items-start gap-1.5 text-sm", className)}>
      <CircleAlert aria-hidden className="mt-0.5 size-3.5 shrink-0" />
      <span className="min-w-0 wrap-anywhere">{children}</span>
    </p>
  );
}

/** An API error inside a page, with a way to sign in if that's what is missing. */
export function ErrorText({ error }: { error: Error }) {
  return (
    <InlineError>
      {error.message}
      {error instanceof ApiError && error.status === 401 && (
        <>
          {" "}
          <SignInLink className="font-medium underline underline-offset-3" />
        </>
      )}
    </InlineError>
  );
}
