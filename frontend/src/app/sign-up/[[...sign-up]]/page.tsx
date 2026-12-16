import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthScreen } from "@/components/auth-screen";
import { InviteOnlySignUp } from "@/components/invite-only-sign-up";

export const metadata: Metadata = { title: "Sign up" };

export default function Page() {
  return (
    <AuthScreen>
      <Suspense>
        <InviteOnlySignUp />
      </Suspense>
    </AuthScreen>
  );
}
