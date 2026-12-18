"use client";

import { SignOutButton, UserButton } from "@clerk/nextjs";
import {
  BarChart3,
  Building2,
  CircleDollarSign,
  FileText,
  History,
  House,
  LayoutDashboard,
  Menu,
  MessageSquare,
  ShieldCheck,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Dialog } from "radix-ui";
import { useState, type ReactNode } from "react";
import { Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { ApiError, type Me } from "@/lib/api";
import { useMe, useTenants } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Item = { href: string; label: string; icon: LucideIcon; active: (path: string) => boolean };

const at = (href: string) => (path: string) => path === href;

/** The same links on every page. They depend only on who is signed in. */
function itemsFor(me: Me): Item[] {
  if (me.persona === "super_admin") {
    return [
      { href: "/admin", label: "Dashboard", icon: LayoutDashboard, active: at("/admin") },
      {
        href: "/admin/organizations",
        label: "Organizations",
        icon: Building2,
        active: (path) => path.startsWith("/admin/organizations") || path.startsWith("/t/"),
      },
      { href: "/admin/usage", label: "Usage", icon: CircleDollarSign, active: at("/admin/usage") },
      {
        href: "/admin/audit-log",
        label: "Audit log",
        icon: History,
        active: at("/admin/audit-log"),
      },
    ];
  }
  if (!me.tenant) return [];
  const base = `/t/${me.tenant.slug}`;
  const page = (name: string, label: string, icon: LucideIcon): Item => ({
    href: `${base}/${name}`,
    label,
    icon,
    active: at(`${base}/${name}`),
  });
  return [
    page("home", "Home", House),
    page("chat", "Ask", MessageSquare),
    page("documents", "Documents", FileText),
    ...(me.persona === "org_admin"
      ? [page("members", "Members", Users), page("insights", "Insights", BarChart3)]
      : []),
  ];
}

const ROLES = { super_admin: "Super admin", org_admin: "Org admin", org_member: "Member" };

export function Shell({ children }: { children: ReactNode }) {
  const me = useMe();
  const [open, setOpen] = useState(false);

  // No invitation, or a disabled account: there is nothing to navigate to.
  if (me.error instanceof ApiError && me.error.status === 403) {
    return <NoAccess title="You don't have access">{me.error.message}</NoAccess>;
  }
  if (me.data?.tenant?.status === "suspended") {
    return (
      <NoAccess title="This organization is suspended">
        {me.data.tenant.name} can&apos;t be used at the moment. Ask the platform administrator.
      </NoAccess>
    );
  }

  // The page renders while /me is still loading, so typing can start at once.
  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <a
        href="#content"
        className="bg-primary text-primary-foreground sr-only z-50 rounded-lg text-sm font-medium focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:px-4 focus:py-2"
      >
        Skip to content
      </a>
      <aside className="bg-card hidden w-60 shrink-0 flex-col border-r md:flex">
        <Sidebar me={me.data} />
      </aside>
      <div className="bg-card flex items-center gap-2 border-b px-3 py-2 md:hidden">
        <Dialog.Root open={open} onOpenChange={setOpen}>
          <Dialog.Trigger asChild>
            <Button variant="ghost" size="icon" aria-label="Open menu">
              <Menu />
            </Button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-40 bg-black/40" />
            <Dialog.Content
              aria-describedby={undefined}
              className="bg-card fixed inset-y-0 left-0 z-50 flex w-64 flex-col overscroll-contain border-r"
            >
              <Dialog.Title className="sr-only">Menu</Dialog.Title>
              <Dialog.Close asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="absolute top-3 right-3"
                  aria-label="Close menu"
                >
                  <X />
                </Button>
              </Dialog.Close>
              <Sidebar me={me.data} onNavigate={() => setOpen(false)} />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
        <span className="font-semibold tracking-tight">rag-lab</span>
        <div className="ml-auto flex size-7 items-center">
          <UserButton />
        </div>
      </div>
      <div
        id="content"
        tabIndex={-1}
        className="min-h-0 min-w-0 flex-1 overflow-y-auto outline-none"
      >
        {children}
      </div>
    </div>
  );
}

function Sidebar({ me, onNavigate }: { me?: Me; onNavigate?: () => void }) {
  const path = usePathname();
  return (
    <>
      <div className="px-5 pt-5 pb-4">
        <Link href="/start" onClick={onNavigate} className="flex items-center gap-2">
          <Logo />
          <span className="text-lg font-semibold tracking-tight">rag-lab</span>
        </Link>
        <p className="text-muted-foreground mt-3 min-h-5 truncate text-xs font-medium tracking-wide uppercase">
          {me && (me.tenant?.name ?? "Platform")}
        </p>
      </div>
      <nav
        aria-label="Main"
        className="flex flex-1 flex-col gap-1 overflow-y-auto overscroll-contain px-3"
      >
        {me &&
          itemsFor(me).map(({ href, label, icon: Icon, active }) => (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active(path) ? "page" : undefined}
              className={cn(
                "focus-visible:ring-ring flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium outline-none focus-visible:ring-2",
                active(path)
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </Link>
          ))}
      </nav>
      {me && (
        <div className="flex items-center gap-3 border-t p-4">
          {/* On a phone the account button is in the top bar. */}
          {!onNavigate && (
            <div className="flex size-7 items-center">
              <UserButton />
            </div>
          )}
          <div className="min-w-0">
            <p className="truncate text-sm font-medium" title={me.email}>
              {me.name || me.email}
            </p>
            <p className="text-muted-foreground text-xs">{ROLES[me.persona]}</p>
          </div>
        </div>
      )}
    </>
  );
}

export function Logo() {
  return (
    <span
      aria-hidden
      className="bg-primary text-primary-foreground flex size-8 items-center justify-center rounded-lg"
    >
      <ShieldCheck className="size-5" />
    </span>
  );
}

function NoAccess({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main role="alert" className="flex min-h-dvh items-center justify-center">
      <Message
        title={title}
        action={
          <SignOutButton>
            <Button variant="outline">Log out</Button>
          </SignOutButton>
        }
      >
        {children}
      </Message>
    </main>
  );
}

/** Around an organization's pages when the super admin looks into it: which one this is,
 * and its sections as tabs. Nothing for anyone else, whose sidebar already has them. */
export function OrgTabs({ slug }: { slug: string }) {
  const me = useMe();
  if (me.data?.persona !== "super_admin") return null;
  return <Tabs slug={slug} />;
}

function Tabs({ slug }: { slug: string }) {
  const path = usePathname();
  const tenants = useTenants();
  const name = tenants.data?.find((tenant) => tenant.slug === slug)?.name ?? slug;
  const tabs = [
    [`/admin/organizations/${slug}`, "Overview"],
    [`/t/${slug}/chat`, "Ask"],
    [`/t/${slug}/documents`, "Documents"],
    [`/t/${slug}/members`, "Members"],
    [`/t/${slug}/insights`, "Insights"],
  ];
  return (
    <div className="bg-card border-b px-4 pt-3 sm:px-8">
      <p className="text-muted-foreground text-xs">
        Viewing <span className="text-foreground font-medium">{name}</span> as super admin. Opening
        its documents or questions is recorded in the audit log.
      </p>
      <nav aria-label="Organization" className="mt-2 flex gap-1 overflow-x-auto">
        {tabs.map(([href, label]) => (
          <Link
            key={href}
            href={href}
            aria-current={path === href ? "page" : undefined}
            className={cn(
              "border-b-2 px-3 py-2 text-sm font-medium",
              path === href
                ? "border-primary text-foreground"
                : "text-muted-foreground hover:text-foreground border-transparent",
            )}
          >
            {label}
          </Link>
        ))}
      </nav>
    </div>
  );
}
