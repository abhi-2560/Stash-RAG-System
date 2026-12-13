import type { ReactNode } from "react";

export function AuthScreen({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-8 px-4 py-12">
      <div className="max-w-sm text-center">
        <p className="text-2xl font-semibold tracking-tight">rag-lab</p>
        <p className="text-muted-foreground mt-2 text-balance">
          Answers from your documents, with{" "}
          <mark className="bg-highlight text-highlight-foreground rounded-sm px-1">
            sources you can check
          </mark>
          .
        </p>
      </div>
      {/* Keeps the space while Clerk loads */}
      <div className="flex min-h-96 items-start">{children}</div>
    </main>
  );
}
