"use client";

import { ArrowRight, FileText, FileUp, MessageSquare, UserPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { Card, Page, PageHeader, StatusBadge } from "@/components/page";
import { LoadError, Loading, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import type { Me } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { useDocuments, useHistory, useInvitations, useMe, useMembers } from "@/lib/queries";

/** An organization's dashboard, which differs for its admins and its members. */
export function Home({ slug }: { slug: string }) {
  const router = useRouter();
  const me = useMe();
  const superAdmin = me.data?.persona === "super_admin";
  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <Loading />;
  if (superAdmin || me.data.tenant?.slug !== slug) {
    return (
      <main>
        <Message
          title="This isn't your organization's home page"
          action={
            <Button variant="outline" onClick={() => router.push("/start")}>
              Go to my dashboard
            </Button>
          }
        />
      </main>
    );
  }
  return me.data.persona === "org_admin" ? (
    <AdminHome slug={slug} me={me.data} />
  ) : (
    <MemberHome slug={slug} me={me.data} />
  );
}

const hello = (me: Me) => (me.name ? `Welcome, ${me.name.split(" ")[0]}` : "Welcome");

function AdminHome({ slug, me }: { slug: string; me: Me }) {
  const scope = { slug, by: "org_admin" } as const;
  const documents = useDocuments(slug);
  const members = useMembers(scope);
  const invitations = useInvitations(scope);
  const count = (status: string) => documents.data?.filter((d) => d.status === status).length;
  const failed = count("failed") ?? 0;
  const base = `/t/${slug}`;

  return (
    <Page>
      <PageHeader
        title={hello(me)}
        description={`How ${me.tenant!.name}'s knowledge base is doing.`}
        action={
          <Button asChild>
            <Link href={`${base}/documents`}>
              <FileUp /> Upload documents
            </Link>
          </Button>
        }
      />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Documents ready" value={count("ready")} href={`${base}/documents`} />
        <Stat label="Documents failed" value={count("failed")} href={`${base}/documents`} />
        <Stat
          label="Active people"
          value={members.data?.filter((m) => m.status === "active").length}
          href={`${base}/members`}
        />
        <Stat
          label="Pending invites"
          value={invitations.data?.filter((i) => !i.expired).length}
          href={`${base}/members`}
        />
      </div>
      <h2 className="pt-2 font-semibold">What you can do</h2>
      <div className="grid gap-4 md:grid-cols-3">
        <Action
          href={`${base}/documents`}
          icon={<FileText />}
          title={failed > 0 ? "Fix failed documents" : "Manage documents"}
          text={
            failed > 0
              ? "Some files could not be processed. Retry or replace them."
              : "Add new files, replace old versions, remove what's outdated."
          }
        />
        <Action
          href={`${base}/members`}
          icon={<UserPlus />}
          title="Invite your team"
          text="Send an invitation email, and choose who is an admin."
        />
        <Action
          href={`${base}/chat`}
          icon={<MessageSquare />}
          title="Ask a question"
          text="Check what your team will see when they ask."
        />
      </div>
    </Page>
  );
}

function MemberHome({ slug, me }: { slug: string; me: Me }) {
  const router = useRouter();
  const documents = useDocuments(slug);
  const history = useHistory(slug);
  const [question, setQuestion] = useState("");
  const base = `/t/${slug}`;
  const ready = documents.data?.filter((d) => d.status === "ready");
  const recent = history.data?.pages[0]?.slice(0, 5);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!question.trim()) return;
    router.push(`${base}/chat?q=${encodeURIComponent(question.trim())}`);
    setQuestion("");
  }

  return (
    <Page>
      <PageHeader
        title={hello(me)}
        description={`Find answers in ${me.tenant!.name}'s documents.`}
      />
      <Card>
        <form onSubmit={submit} className="flex flex-wrap gap-2">
          <Input
            aria-label="What do you want to know?"
            placeholder="What do you want to know?"
            maxLength={2000}
            className="h-10 min-w-52 flex-1"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
          />
          <Button type="submit" size="lg" disabled={!question.trim()}>
            Continue <ArrowRight />
          </Button>
        </form>
        <p className="text-muted-foreground mt-2 text-xs">
          You can review your question before it is sent.
        </p>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <List title="Your recent questions" href={`${base}/chat`} link="Open Ask">
          {!recent ? (
            history.isError ? (
              <Empty>Your questions could not be loaded.</Empty>
            ) : (
              <Skeleton className="h-16" />
            )
          ) : recent.length === 0 ? (
            <Empty>Questions you ask will appear here.</Empty>
          ) : (
            recent.map((past) => (
              <li key={past.id} className="flex items-baseline gap-3 py-2.5 text-sm">
                <Link
                  href={`${base}/chat?c=${past.conversationId}`}
                  className="min-w-0 flex-1 truncate hover:underline"
                >
                  {past.question}
                </Link>
                <span className="text-muted-foreground shrink-0 text-xs">
                  {timeAgo(past.createdAt)}
                </span>
              </li>
            ))
          )}
        </List>
        <List title="Available documents" href={`${base}/documents`} link="See all">
          {!ready ? (
            documents.isError ? (
              <Empty>Documents could not be loaded.</Empty>
            ) : (
              <Skeleton className="h-16" />
            )
          ) : ready.length === 0 ? (
            <Empty>No documents yet. Your org admins add them.</Empty>
          ) : (
            ready.slice(0, 5).map((document) => (
              <li key={document.id} className="flex items-center gap-3 py-2.5 text-sm">
                <span className="min-w-0 flex-1 truncate">{document.title}</span>
                <StatusBadge status="ready" />
              </li>
            ))
          )}
        </List>
      </div>
    </Page>
  );
}

export function Stat({ label, value, href }: { label: string; value?: number; href: string }) {
  return (
    <Link
      href={href}
      className="bg-card hover:border-ring focus-visible:ring-ring rounded-xl border p-5 outline-none focus-visible:ring-2"
    >
      <p className="text-muted-foreground text-sm">{label}</p>
      {value === undefined ? (
        <Skeleton className="mt-2 h-9 w-12" />
      ) : (
        <p className="mt-1 text-3xl font-semibold tabular-nums">{value}</p>
      )}
    </Link>
  );
}

function Action(props: { href: string; icon: ReactNode; title: string; text: string }) {
  return (
    <Link
      href={props.href}
      className="bg-card hover:border-ring focus-visible:ring-ring rounded-xl border p-5 outline-none focus-visible:ring-2"
    >
      <span className="bg-primary/10 text-primary flex size-10 items-center justify-center rounded-lg [&_svg]:size-5">
        {props.icon}
      </span>
      <p className="mt-3 font-medium">{props.title}</p>
      <p className="text-muted-foreground mt-1 text-sm">{props.text}</p>
    </Link>
  );
}

function List(props: { title: string; href: string; link: string; children: ReactNode }) {
  return (
    <Card>
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-semibold">{props.title}</h2>
        <Link href={props.href} className="text-primary text-sm font-medium hover:underline">
          {props.link}
        </Link>
      </div>
      <ul className="mt-2 divide-y">{props.children}</ul>
    </Card>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <li className="text-muted-foreground py-4 text-sm">{children}</li>;
}
