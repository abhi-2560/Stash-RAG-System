import { Building2, FileSearch, FileUp, Lock, MessageSquare, Quote, Users } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";
import { LandingActions } from "@/components/landing-actions";
import { Logo } from "@/components/shell";
import { ThemeToggle } from "@/components/theme-toggle";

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
      <header className="bg-background/85 sticky top-0 z-10 border-b backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center gap-8 px-5 py-3">
          <Link href="/" className="flex items-center gap-2.5">
            <Logo />
            <span className="text-lg font-semibold tracking-tight">rag-lab</span>
          </Link>
          <nav
            aria-label="Page sections"
            className="text-muted-foreground hidden gap-6 text-sm font-medium md:flex"
          >
            {[
              ["#how", "How it works"],
              ["#features", "Features"],
              ["#roles", "Who it's for"],
            ].map(([href, label]) => (
              <a key={href} href={href} className="hover:text-foreground transition-colors">
                {label}
              </a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <Suspense>
              <LandingActions size="sm" />
            </Suspense>
          </div>
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 py-14 md:py-24 lg:grid-cols-[1.05fr_1fr] lg:gap-16">
          <div>
            <p className="bg-card text-primary w-fit rounded-full border px-3 py-1 text-sm font-medium shadow-xs">
              A private knowledge assistant for teams
            </p>
            <h1 className="mt-5 text-4xl leading-[1.1] font-semibold tracking-tight text-balance sm:text-5xl">
              Answers from your company&apos;s documents, with{" "}
              <mark className="bg-highlight text-highlight-foreground rounded-md box-decoration-clone px-1.5">
                sources you can check
              </mark>
            </h1>
            <p className="text-muted-foreground mt-6 max-w-xl text-lg leading-relaxed text-pretty">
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
          <div className="mx-auto max-w-6xl px-5 py-16 md:py-20">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">How it works</h2>
            <ol className="mt-10 grid gap-10 md:grid-cols-3 md:gap-8">
              {STEPS.map(([Icon, title, text], index) => (
                <li key={title} className="border-t pt-6">
                  <span className="bg-primary text-primary-foreground -mt-10 flex size-8 items-center justify-center rounded-full text-sm font-semibold tabular-nums">
                    {index + 1}
                  </span>
                  <h3 className="mt-5 flex items-center gap-2 text-lg font-semibold tracking-tight">
                    <Icon className="text-primary size-5" aria-hidden />
                    {title}
                  </h3>
                  <p className="text-muted-foreground mt-2 max-w-sm">{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" className="mx-auto max-w-6xl scroll-mt-16 px-5 py-16 md:py-20">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Features</h2>
          <ul className="bg-border mt-10 grid gap-px overflow-hidden rounded-2xl border shadow-xs sm:grid-cols-2">
            {FEATURES.map(([Icon, title, text]) => (
              <li key={title} className="bg-card flex gap-4 p-6 sm:p-8">
                <span className="bg-primary/10 text-primary flex size-10 shrink-0 items-center justify-center rounded-lg">
                  <Icon className="size-5" aria-hidden />
                </span>
                <div>
                  <h3 className="font-semibold tracking-tight">{title}</h3>
                  <p className="text-muted-foreground mt-1.5 text-sm leading-relaxed">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section id="roles" className="bg-card scroll-mt-16 border-t">
          <div className="mx-auto max-w-6xl px-5 py-16 md:py-20">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Who it&apos;s for</h2>
            <dl className="mt-8 divide-y border-y">
              {ROLES.map(([title, text]) => (
                <div key={title} className="grid gap-2 py-6 md:grid-cols-[1fr_2fr] md:gap-8">
                  <dt className="font-semibold tracking-tight">{title}</dt>
                  <dd className="text-muted-foreground max-w-2xl">{text}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      </main>

      <footer className="bg-sidebar text-sidebar-muted">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-8 text-sm">
          <span className="text-sidebar-foreground flex items-center gap-2 font-semibold">
            <Logo inverted />
            rag-lab
          </span>
          <span>Access is by invitation. Ask your organization&apos;s admin for an invite.</span>
        </div>
      </footer>
    </div>
  );
}

/** An illustration of the product: one question, its cited answer, and the passage behind it. */
function Preview() {
  return (
    <figure
      aria-label="Example of a question and a cited answer"
      className="bg-card min-w-0 rounded-2xl border shadow-lg"
    >
      <div className="p-5 sm:p-7">
        <p className="bg-secondary text-secondary-foreground ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md px-4 py-2.5 text-sm font-medium">
          How many days of paid leave do we get?
        </p>
        <p className="mt-6 text-[0.9375rem] leading-7">
          Full-time employees get 24 days of paid leave per year
          <Marker>1</Marker>. Up to 5 unused days carry over to the next year
          <Marker>2</Marker>.
        </p>
      </div>
      <div className="bg-muted/50 space-y-2 rounded-b-2xl border-t p-5 sm:px-7">
        <p className="text-muted-foreground text-xs font-medium">Sources</p>
        <div className="bg-card rounded-xl border p-3 text-sm shadow-xs">
          <div className="flex items-center gap-2">
            <Marker>1</Marker>
            <span className="font-medium">Leave policy</span>
            <span className="text-muted-foreground ml-auto text-xs">page 2</span>
          </div>
          <p className="text-muted-foreground mt-2 leading-relaxed">
            Each full-time employee is entitled to{" "}
            <span className="bg-highlight/60 text-foreground rounded-sm box-decoration-clone px-0.5">
              24 days of paid leave in each calendar year
            </span>
            .
          </p>
        </div>
        <div className="bg-card flex items-center gap-2 rounded-xl border p-3 text-sm shadow-xs">
          <Marker>2</Marker>
          <span className="font-medium">Employee handbook</span>
          <span className="text-muted-foreground ml-auto text-xs">page 14</span>
        </div>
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
