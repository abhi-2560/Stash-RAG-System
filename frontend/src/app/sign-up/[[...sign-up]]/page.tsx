import { SignUp } from "@clerk/nextjs";
import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthScreen } from "@/components/auth-screen";

export const metadata: Metadata = { title: "Create an account" };

export default function Page() {
  return (
    <AuthScreen>
      <Suspense>
        <SignUp />
      </Suspense>
    </AuthScreen>
  );
}
