"use client";

import { useAuth } from "@clerk/nextjs";
import Link from "next/link";
import { Button } from "@/components/ui/button";

/** Log in and Sign up, or the way back into the app for someone already signed in. */
export function LandingActions({ size }: { size: "sm" | "lg" }) {
  const { isSignedIn } = useAuth();
  return (
    <div className="flex flex-wrap gap-2">
      {isSignedIn ? (
        <Button asChild size={size}>
          <Link href="/start">Open dashboard</Link>
        </Button>
      ) : (
        <>
          <Button asChild size={size} variant="outline">
            <Link href="/sign-in">Log in</Link>
          </Button>
          <Button asChild size={size}>
            <Link href="/sign-up">Sign up</Link>
          </Button>
        </>
      )}
    </div>
  );
}
