"use client";

import { LoaderCircle } from "lucide-react";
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
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  /** "h2" when the page already has its own title above the message. */
  as?: "h1" | "h2";
}) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-4 py-20 text-center">
      <Heading className="text-lg font-semibold text-balance">{title}</Heading>
      {children && <p className="text-muted-foreground text-pretty">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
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
    <p role="alert" className={cn("text-destructive text-sm", className)}>
      {children}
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
