import type { Metadata } from "next";
import { Insights } from "@/components/insights";

export const metadata: Metadata = { title: "Insights" };

// The (app) layout's Suspense boundary covers waiting for params.
export default async function Page({ params }: PageProps<"/t/[slug]/insights">) {
  const { slug } = await params;
  return <Insights key={slug} slug={slug} />;
}
