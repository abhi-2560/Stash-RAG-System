import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "@/components/shell";

export function AuthScreen({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-8 px-4 py-16">
      <Link
        href="/"
        className="text-muted-foreground hover:text-foreground absolute top-5 left-5 flex items-center gap-1.5 text-sm"
      >
        <ArrowLeft className="size-4" /> Home
      </Link>
      <div className="flex max-w-sm flex-col items-center text-center">
        <Logo />
        <p className="mt-3 text-2xl font-semibold tracking-tight">rag-lab</p>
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
