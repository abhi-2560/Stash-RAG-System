import type { Metadata } from "next";
import { Chat } from "@/components/chat";

export const metadata: Metadata = { title: "Ask" };

// The (app) layout's Suspense boundary covers waiting for params.
export default async function Page({ params }: PageProps<"/t/[slug]/chat">) {
  const { slug } = await params;
  return <Chat key={slug} slug={slug} />;
}
