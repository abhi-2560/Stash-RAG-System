import { Building2, FileSearch, FileUp, Lock, MessageSquare, Quote, Users } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";
import { LandingActions } from "@/components/landing-actions";
import { Logo } from "@/components/shell";

const STEPS = [
  [FileUp, "Upload", "Org admins add PDF, Word, HTML or Markdown files to the knowledge base."],
  [MessageSquare, "Ask", "Anyone in the organization asks a question in their own words."],
  [FileSearch, "Verify", "Each answer links to the passages it came from, so you can check it."],
] as const;

const FEATURES = [
  [Quote, "Answers with citations", "Open any source next to the answer and read the passage."],
  [
    Building2,
    "Separate per organization",
    "Questions are answered only from your organization's own documents.",
  ],
  [
    Users,
    "Roles that match your team",
    "Admins look after documents and people. Members ask and read.",
  ],
  [
    Lock,
    "Access by invitation",
    "People join when an admin invites their email, and can be disabled at any time.",
  ],
] as const;

const ROLES = [
  [
    "Organization admins",
    "Upload and replace documents, invite colleagues, choose who is an admin, and switch off access.",
  ],
  ["Team members", "Ask questions, read the source documents, and come back to earlier answers."],
  [
    "Platform owner",
    "Create organizations, invite their first admin, and suspend or restore them.",
  ],
] as const;

export function Landing() {
  return (
    <div className="min-h-dvh">
      <header className="bg-background/90 sticky top-0 z-10 border-b backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center gap-6 px-5 py-3">
          <Link href="/" className="flex items-center gap-2">
            <Logo />
            <span className="text-lg font-semibold tracking-tight">rag-lab</span>
          </Link>
          <nav
            aria-label="Page sections"
            className="text-muted-foreground hidden gap-5 text-sm md:flex"
          >
            <a href="#how" className="hover:text-foreground">
              How it works
            </a>
            <a href="#features" className="hover:text-foreground">
              Features
            </a>
            <a href="#roles" className="hover:text-foreground">
              Who it&apos;s for
            </a>
          </nav>
          <div className="ml-auto">
            <Suspense>
              <LandingActions size="sm" />
            </Suspense>
          </div>
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 py-16 md:py-24 lg:grid-cols-2">
          <div>
            <p className="text-primary text-sm font-medium">
              A private knowledge assistant for teams
            </p>
            <h1 className="mt-3 text-4xl font-semibold tracking-tight text-balance sm:text-5xl">
              Answers from your company&apos;s documents, with{" "}
              <mark className="bg-highlight text-highlight-foreground rounded-md px-1.5">
                sources you can check
              </mark>
            </h1>
            <p className="text-muted-foreground mt-5 max-w-xl text-lg text-pretty">
              Put your handbooks, policies and runbooks in one place. Your team asks in plain
              language and gets an answer that shows where it came from. If the documents don&apos;t
              cover it, rag-lab says so.
            </p>
            <div className="mt-8">
              <Suspense>
                <LandingActions size="lg" />
              </Suspense>
            </div>
          </div>
          <Preview />
        </section>

        <section id="how" className="bg-card scroll-mt-16 border-y">
          <div className="mx-auto max-w-6xl px-5 py-16">
            <h2 className="text-2xl font-semibold tracking-tight">How it works</h2>
            <ol className="mt-8 grid gap-6 md:grid-cols-3">
              {STEPS.map(([Icon, title, text], index) => (
                <li key={title} className="bg-background rounded-xl border p-6">
                  <div className="flex items-center gap-3">
                    <span className="bg-primary/10 text-primary flex size-10 items-center justify-center rounded-lg">
                      <Icon className="size-5" aria-hidden />
                    </span>
                    <span className="text-muted-foreground font-mono text-sm">0{index + 1}</span>
                  </div>
                  <h3 className="mt-4 font-semibold">{title}</h3>
                  <p className="text-muted-foreground mt-1 text-sm">{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" className="mx-auto max-w-6xl scroll-mt-16 px-5 py-16">
          <h2 className="text-2xl font-semibold tracking-tight">Features</h2>
          <ul className="mt-8 grid gap-6 sm:grid-cols-2">
            {FEATURES.map(([Icon, title, text]) => (
              <li key={title} className="flex gap-4">
                <span className="bg-primary/10 text-primary flex size-10 shrink-0 items-center justify-center rounded-lg">
                  <Icon className="size-5" aria-hidden />
                </span>
                <div>
                  <h3 className="font-semibold">{title}</h3>
                  <p className="text-muted-foreground mt-1 text-sm">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section id="roles" className="bg-card scroll-mt-16 border-t">
          <div className="mx-auto max-w-6xl px-5 py-16">
            <h2 className="text-2xl font-semibold tracking-tight">Who it&apos;s for</h2>
            <ul className="mt-8 grid gap-6 md:grid-cols-3">
              {ROLES.map(([title, text]) => (
                <li key={title} className="bg-background rounded-xl border p-6">
                  <h3 className="font-semibold">{title}</h3>
                  <p className="text-muted-foreground mt-2 text-sm">{text}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </main>

      <footer className="border-t">
        <div className="text-muted-foreground mx-auto flex max-w-6xl flex-wrap justify-between gap-2 px-5 py-6 text-sm">
          <span>rag-lab</span>
          <span>Access is by invitation. Ask your organization&apos;s admin for an invite.</span>
        </div>
      </footer>
    </div>
  );
}

/** An illustration of the product: one question and its cited answer. */
function Preview() {
  return (
    <figure
      aria-label="Example of a question and a cited answer"
      className="bg-card rounded-2xl border p-6 shadow-sm"
    >
      <p className="bg-muted ml-auto w-fit max-w-[85%] rounded-xl px-4 py-2 text-sm">
        How many days of paid leave do we get?
      </p>
      <p className="mt-5 text-sm leading-relaxed">
        Full-time employees get 24 days of paid leave per year
        <Marker>1</Marker>. Up to 5 unused days carry over to the next year
        <Marker>2</Marker>.
      </p>
      <div className="mt-5 space-y-2 border-t pt-4">
        <p className="text-muted-foreground text-xs font-medium">Sources</p>
        {[
          ["1", "Leave policy", "page 2"],
          ["2", "Employee handbook", "page 14"],
        ].map(([n, title, page]) => (
          <div
            key={n}
            className="bg-background flex items-center gap-3 rounded-lg border px-3 py-2 text-sm"
          >
            <Marker>{n}</Marker>
            <span className="font-medium">{title}</span>
            <span className="text-muted-foreground ml-auto text-xs">{page}</span>
          </div>
        ))}
      </div>
    </figure>
  );
}

function Marker({ children }: { children: string }) {
  return (
    <span className="bg-highlight text-highlight-foreground ml-1 inline-flex size-5 items-center justify-center rounded-md align-text-top font-mono text-[0.7rem]">
      {children}
    </span>
  );
}
