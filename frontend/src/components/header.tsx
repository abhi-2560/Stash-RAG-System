"use client";

import { UserButton } from "@clerk/nextjs";
import { Check, ChevronsUpDown } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useMe, useTenants } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function Header() {
  const pathname = usePathname();
  const me = useMe();
  const slug = pathname.match(/^\/t\/([^/]+)/)?.[1];
  const isSuperAdmin = me.data?.persona === "super_admin";
  const tenant = me.data?.tenant;

  // Someone may follow a link to an organization they don't belong to.
  const hasAccess = !me.data || isSuperAdmin || tenant?.slug === slug;

  return (
    <header className="bg-card flex flex-wrap items-center gap-x-4 gap-y-1 border-b px-4 py-2">
      <Link href="/" className="font-semibold tracking-tight">
        rag-lab
      </Link>
      {isSuperAdmin ? (
        <TenantMenu current={slug} />
      ) : (
        tenant && <span className="text-muted-foreground text-sm">{tenant.name}</span>
      )}
      <nav className="order-last flex w-full gap-1 sm:order-none sm:w-auto" aria-label="Main">
        {slug && hasAccess && (
          <>
            <NavLink href={`/t/${slug}/chat`}>Ask</NavLink>
            <NavLink href={`/t/${slug}/documents`}>Documents</NavLink>
            {me.data?.persona === "org_admin" && (
              <NavLink href={`/t/${slug}/members`}>Members</NavLink>
            )}
          </>
        )}
        {isSuperAdmin && <NavLink href="/admin">Admin</NavLink>}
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

/** The super admin can open any organization. */
function TenantMenu({ current }: { current?: string }) {
  const router = useRouter();
  const page = usePathname().endsWith("/documents") ? "documents" : "chat";
  const tenants = useTenants();
  const options = tenants.data ?? [];
  const name = options.find((option) => option.slug === current)?.name ?? current;

  if (options.length === 0) {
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
