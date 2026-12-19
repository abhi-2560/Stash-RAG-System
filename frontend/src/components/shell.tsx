"use client";

import { useClerk, useUser } from "@clerk/nextjs";
import {
  BarChart3,
  Building2,
  ChevronsUpDown,
  CircleDollarSign,
  Eye,
  FileText,
  History,
  House,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  ShieldCheck,
  User,
  Users,
  UserX,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Dialog } from "radix-ui";
import { useState, type ReactNode } from "react";
import { Avatar } from "@/components/page";
import { Message } from "@/components/states";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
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

function useSignOut() {
  const { signOut } = useClerk();
  const [signingOut, setSigningOut] = useState(false);

  function trigger() {
    if (signingOut) return;
    setSigningOut(true);
    void signOut({ redirectUrl: "/" }).catch(() => setSigningOut(false));
  }

  return { signingOut, trigger };
}

export function Shell({ children }: { children: ReactNode }) {
  const me = useMe();
  const [open, setOpen] = useState(false);
  const { signingOut, trigger: handleSignOut } = useSignOut();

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
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <header className="bg-card flex h-13 shrink-0 items-center gap-2 border-b px-3 shadow-xs sm:px-6">
          <div className="flex items-center gap-2 md:hidden">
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
          </div>
          <div className="ml-auto flex items-center gap-2">
            {me.data && (
              <div className="md:hidden">
                <AccountMenu me={me.data} compact />
              </div>
            )}
            <ThemeToggle />
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleSignOut}
              disabled={signingOut}
            >
              <LogOut aria-hidden />
              {signingOut ? "Signing out…" : "Sign out"}
            </Button>
          </div>
        </header>
        <div
          id="content"
          tabIndex={-1}
          className="min-h-0 min-w-0 flex-1 overflow-y-auto outline-none"
        >
          {children}
        </div>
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
                  ? "bg-sidebar-active text-sidebar-active-foreground before:bg-highlight before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full"
                  : "text-sidebar-muted hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
              )}
            >
              <Icon className="size-4.5 shrink-0" aria-hidden />
              {label}
            </Link>
          ))}
      </nav>
      {me && (
        <div className="border-sidebar-border border-t p-3">
          <AccountMenu me={me} onNavigate={onNavigate} />
        </div>
      )}
    </>
  );
}

function AccountMenu({
  me,
  compact = false,
  onNavigate,
}: {
  me: Me;
  compact?: boolean;
  onNavigate?: () => void;
}) {
  const { user } = useUser();
  const { signingOut, trigger: handleSignOut } = useSignOut();
  const displayName = me.name || user?.fullName || me.email;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        {compact ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label="Account menu"
            className="rounded-full"
          >
            <Avatar name={displayName} />
          </Button>
        ) : (
          <button
            type="button"
            aria-label="Account menu"
            className="hover:bg-sidebar-accent focus-visible:ring-sidebar-foreground/60 flex w-full cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 text-left transition-colors outline-none focus-visible:ring-2"
          >
            <Avatar name={displayName} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium" title={me.email}>
                {displayName}
              </span>
              <span className="text-sidebar-muted block text-xs">{ROLES[me.persona]}</span>
            </span>
            <ChevronsUpDown aria-hidden className="text-sidebar-muted size-4 shrink-0" />
          </button>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align={compact ? "end" : "start"} side="top" className="w-60">
        <DropdownMenuLabel className="font-normal">
          <p className="truncate text-sm font-medium">{displayName}</p>
          <p className="text-muted-foreground truncate text-xs">{me.email}</p>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/profile" onClick={onNavigate}>
            <User aria-hidden />
            View my profile
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem disabled={signingOut} onSelect={handleSignOut}>
          <LogOut aria-hidden />
          {signingOut ? "Signing out…" : "Sign out"}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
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
  const { signingOut, trigger: handleSignOut } = useSignOut();
  return (
    <main role="alert" className="flex min-h-dvh items-center justify-center">
      <Message
        icon={UserX}
        title={title}
        action={
          <Button variant="outline" onClick={handleSignOut} disabled={signingOut}>
            {signingOut ? "Logging out…" : "Log out"}
          </Button>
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
