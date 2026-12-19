import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "@/components/shell";

/** The product's promise beside the form on a wide screen, above it on a narrow one. */
export function AuthScreen({ children }: { children: ReactNode }) {
  return (
    <main className="grid min-h-dvh content-start lg:grid-cols-2 lg:content-stretch">
      <div className="lg:bg-sidebar lg:text-sidebar-foreground flex flex-col items-center px-4 pt-5 text-center lg:items-start lg:px-14 lg:py-10 lg:text-left">
        <Link
          href="/"
          className="focus-visible:ring-ring flex items-center gap-1.5 self-start rounded-sm text-sm opacity-75 outline-none hover:opacity-100 focus-visible:ring-2"
        >
          <ArrowLeft className="size-4" /> Home
        </Link>
        <div className="mt-8 flex flex-col items-center lg:my-auto lg:items-start">
          <div className="flex items-center gap-2.5">
            <Logo />
            <p className="text-2xl font-semibold tracking-tight">rag-lab</p>
          </div>
          <p className="mt-3 max-w-md text-balance opacity-90 lg:mt-8 lg:text-4xl lg:leading-tight lg:font-semibold lg:tracking-tight">
            Answers from your documents, with{" "}
            <mark className="bg-highlight text-highlight-foreground rounded-sm box-decoration-clone px-1">
              sources you can check
            </mark>
            .
          </p>
        </div>
      </div>
      <div className="flex justify-center px-4 py-8 lg:items-center lg:py-16">
        {/* Keeps the space while Clerk loads */}
        <div className="flex min-h-96 items-start">{children}</div>
      </div>
    </main>
  );
}
