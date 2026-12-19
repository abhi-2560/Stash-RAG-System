"use client";

import { SignUp } from "@clerk/nextjs";
import { MailCheck } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Card } from "@/components/page";
import { Button } from "@/components/ui/button";

/** Shows the form only to people who came through an invitation link. This is for clarity;
 * what actually stops other sign-ups is Clerk's Restricted mode. */
export function InviteOnlySignUp() {
  const path = usePathname();
  const params = useSearchParams();
  // Decided once: Clerk may change the address while the person completes the form.
  const [invited] = useState(() => params.has("__clerk_ticket") || path !== "/sign-up");
  if (invited) return <SignUp />;
  return (
    <Card className="max-w-sm p-8 text-center shadow-lg sm:p-8">
      <span className="bg-primary/10 text-primary mx-auto flex size-12 items-center justify-center rounded-full">
        <MailCheck className="size-6" aria-hidden />
      </span>
      <h1 className="mt-4 text-lg font-semibold">You need an invitation to sign up</h1>
      <p className="text-muted-foreground mt-2 text-sm text-pretty">
        Accounts are created from an invitation email. Open the link in that email, or ask your
        organization&apos;s admin to invite you.
      </p>
      <p className="text-muted-foreground mt-4 text-sm">Already have an account?</p>
      <Button asChild className="mt-2 w-full">
        <Link href="/sign-in">Log in</Link>
      </Button>
    </Card>
  );
}
