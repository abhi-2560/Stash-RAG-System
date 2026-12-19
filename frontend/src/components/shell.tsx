"use client";

import { SignOutButton, UserButton } from "@clerk/nextjs";
import {
  BarChart3,
  Building2,
  CircleDollarSign,
  Eye,
  FileText,
  History,
  House,
  LayoutDashboard,
  Menu,
  MessageSquare,
  ShieldCheck,
  Users,
  UserX,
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
      <aside className="bg-sidebar text-sidebar-foreground border-sidebar-border hidden w-64 shrink-0 flex-col border-r md:flex">
        <Sidebar me={me.data} />
      </aside>
      <div className="bg-card flex items-center gap-2 border-b px-3 py-2 shadow-xs md:hidden">
        <Dialog.Root open={open} onOpenChange={setOpen}>
          <Dialog.Trigger asChild>
            <Button variant="ghost" size="icon" aria-label="Open menu">
              <Menu />
            </Button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="data-open:animate-in data-open:fade-in-0 fixed inset-0 z-40 bg-black/50" />
            <Dialog.Content
              aria-describedby={undefined}
              className="bg-sidebar text-sidebar-foreground data-open:animate-in data-open:slide-in-from-left fixed inset-y-0 left-0 z-50 flex w-64 flex-col overscroll-contain shadow-lg"
            >
              <Dialog.Title className="sr-only">Menu</Dialog.Title>
              <Dialog.Close asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-sidebar-muted hover:bg-sidebar-accent hover:text-sidebar-foreground dark:hover:bg-sidebar-accent absolute top-4 right-3"
                  aria-label="Close menu"
                >
                  <X />
                </Button>
              </Dialog.Close>
              <Sidebar me={me.data} onNavigate={() => setOpen(false)} />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
        <span className="flex items-center gap-2 font-semibold tracking-tight">
          <Logo />
          rag-lab
        </span>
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
  const workspace = me && (me.tenant?.name ?? "Platform");
  const ring = "outline-none focus-visible:ring-2 focus-visible:ring-sidebar-foreground/60";
  return (
    <>
      <div className="px-4 pt-5 pb-4">
        <Link
          href="/start"
          onClick={onNavigate}
          className={cn("flex w-fit items-center gap-2.5 rounded-lg px-1", ring)}
        >
          <Logo inverted />
          <span className="text-lg font-semibold tracking-tight">rag-lab</span>
        </Link>
        <div className="border-sidebar-border mt-5 flex min-h-14 items-center gap-2.5 rounded-xl border px-3 py-2">
          {workspace && (
            <>
              <span
                aria-hidden
                className="bg-sidebar-accent flex size-8 shrink-0 items-center justify-center rounded-lg text-sm font-semibold uppercase"
              >
                {workspace[0]}
              </span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium" title={workspace}>
                  {workspace}
                </span>
                <span className="text-sidebar-muted block text-xs">
                  {me.tenant ? "Organization" : "Administration"}
                </span>
              </span>
            </>
          )}
        </div>
      </div>
      <nav
        aria-label="Main"
        className="flex flex-1 flex-col gap-0.5 overflow-y-auto overscroll-contain px-3"
      >
        {me &&
          itemsFor(me).map(({ href, label, icon: Icon, active }) => (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active(path) ? "page" : undefined}
              className={cn(
                "group relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                ring,
                active(path)
                  ? "bg-sidebar-accent text-sidebar-foreground before:bg-highlight before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full"
                  : "text-sidebar-muted hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
              )}
            >
              <Icon className="size-4.5 shrink-0" aria-hidden />
              {label}
            </Link>
          ))}
      </nav>
      {me && (
        <div className="border-sidebar-border flex items-center gap-3 border-t p-4">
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
            <p className="text-sidebar-muted text-xs">{ROLES[me.persona]}</p>
          </div>
        </div>
      )}
    </>
  );
}

export function Logo({ inverted = false }: { inverted?: boolean }) {
  return (
    <span
      aria-hidden
      className={cn(
        "flex size-8 shrink-0 items-center justify-center rounded-lg",
        inverted ? "bg-sidebar-foreground text-sidebar" : "bg-primary text-primary-foreground",
      )}
    >
      <ShieldCheck className="size-5" />
    </span>
  );
}

function NoAccess({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main role="alert" className="flex min-h-dvh items-center justify-center">
      <Message
        icon={UserX}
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
      <p className="text-muted-foreground flex items-start gap-1.5 text-xs">
        <Eye aria-hidden className="mt-px size-3.5 shrink-0" />
        <span>
          Viewing <span className="text-foreground font-medium">{name}</span> as super admin.
          Opening its documents or questions is recorded in the audit log.
        </span>
      </p>
      <nav aria-label="Organization" className="mt-2 flex gap-1 overflow-x-auto">
        {tabs.map(([href, label]) => (
          <Link
            key={href}
            href={href}
            aria-current={path === href ? "page" : undefined}
            className={cn(
              "focus-visible:ring-ring rounded-t-md border-b-2 px-3 py-2 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-inset",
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
