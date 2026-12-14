"use client";

import { UserButton } from "@clerk/nextjs";
import { Check, ChevronsUpDown } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { lastTenant } from "@/lib/last-tenant";
import { useMe, useTenants } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function Header() {
  const pathname = usePathname();
  const me = useMe();
  const slug = pathname.match(/^\/t\/([^/]+)/)?.[1];

  useEffect(() => {
    if (slug) lastTenant.set(slug);
  }, [slug]);

  // Someone may follow a link to an organization they don't belong to.
  const hasAccess =
    !me.data || me.data.isSuperAdmin || me.data.memberships.some((m) => m.tenantSlug === slug);

  return (
    <header className="bg-card flex flex-wrap items-center gap-x-4 gap-y-1 border-b px-4 py-2">
      <Link href="/" className="font-semibold tracking-tight">
        rag-lab
      </Link>
      {me.data && (
        <TenantMenu
          current={hasAccess ? slug : undefined}
          isSuperAdmin={me.data.isSuperAdmin}
          memberships={me.data.memberships.map((m) => ({ slug: m.tenantSlug, name: m.tenantName }))}
        />
      )}
      <nav className="order-last flex w-full gap-1 sm:order-none sm:w-auto" aria-label="Main">
        {slug && hasAccess && (
          <>
            <NavLink href={`/t/${slug}/chat`}>Ask</NavLink>
            <NavLink href={`/t/${slug}/documents`}>Documents</NavLink>
          </>
        )}
        {me.data?.isSuperAdmin && <NavLink href="/admin">Admin</NavLink>}
      </nav>
      <div className="ml-auto flex h-7 w-7 items-center">
        <UserButton />
      </div>
    </header>
  );
}

function NavLink({ href, children }: { href: string; children: ReactNode }) {
  const active = usePathname() === href;
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "focus-visible:ring-ring rounded-md px-2.5 py-1 text-sm font-medium outline-none focus-visible:ring-2",
        active ? "bg-secondary" : "text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
    </Link>
  );
}

type Option = { slug: string; name: string };

function TenantMenu({
  current,
  isSuperAdmin,
  memberships,
}: {
  current?: string;
  isSuperAdmin: boolean;
  memberships: Option[];
}) {
  const router = useRouter();
  const page = usePathname().endsWith("/documents") ? "documents" : "chat";
  const all = useTenants(isSuperAdmin); // super admins can open any organization
  const options: Option[] = isSuperAdmin ? (all.data ?? memberships) : memberships;
  const name = options.find((option) => option.slug === current)?.name ?? current;

  if (options.length === 0 || (options.length === 1 && current === options[0].slug)) {
    return name ? <span className="text-muted-foreground text-sm">{name}</span> : null;
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="max-w-52">
          <span className="truncate">{name ?? "Choose organization"}</span>
          <ChevronsUpDown className="text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-auto min-w-48 overflow-y-auto">
        {options.map((option) => (
          <DropdownMenuItem
            key={option.slug}
            onSelect={() => router.push(`/t/${option.slug}/${page}`)}
          >
            <Check className={cn(option.slug !== current && "invisible")} />
            {option.name}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
