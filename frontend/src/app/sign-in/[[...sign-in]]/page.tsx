import { SignIn } from "@clerk/nextjs";
import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthScreen } from "@/components/auth-screen";

export const metadata: Metadata = { title: "Sign in" };

export default function Page() {
  return (
    <AuthScreen>
      <Suspense>
        <SignIn />
      </Suspense>
    </AuthScreen>
  );
}
