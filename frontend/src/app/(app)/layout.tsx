import { auth } from "@clerk/nextjs/server";
import { Suspense, type ReactNode } from "react";
import { Providers } from "@/components/providers";
import { Shell } from "@/components/shell";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <Suspense>
      <SignedIn>
        <Shell>{children}</Shell>
      </SignedIn>
    </Suspense>
  );
}

async function SignedIn({ children }: { children: ReactNode }) {
  const { isAuthenticated, userId, redirectToSignIn } = await auth();
  if (!isAuthenticated) return redirectToSignIn();
  return <Providers initialUserId={userId}>{children}</Providers>;
}
