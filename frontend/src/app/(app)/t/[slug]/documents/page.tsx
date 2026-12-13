import type { Metadata } from "next";
import { Documents } from "@/components/documents";

export const metadata: Metadata = { title: "Documents" };

// The (app) layout's Suspense boundary covers waiting for params.
export default async function Page({ params }: PageProps<"/t/[slug]/documents">) {
  const { slug } = await params;
  return <Documents key={slug} slug={slug} />;
}
