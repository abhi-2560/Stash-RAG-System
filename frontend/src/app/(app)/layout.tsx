import { auth } from "@clerk/nextjs/server";
import { Suspense, type ReactNode } from "react";
import { Header } from "@/components/header";
import { Providers } from "@/components/providers";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <Suspense>
      <SignedIn>
        <Providers>
          <div className="flex h-dvh flex-col">
            <Header />
            <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
          </div>
        </Providers>
      </SignedIn>
    </Suspense>
  );
}

async function SignedIn({ children }: { children: ReactNode }) {
  const { isAuthenticated, redirectToSignIn } = await auth();
  if (!isAuthenticated) return redirectToSignIn();
  return children;
}
