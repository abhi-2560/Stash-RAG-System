import type { Metadata } from "next";
import { Home } from "@/components/home";

export const metadata: Metadata = { title: "Home" };

// The (app) layout's Suspense boundary covers waiting for params.
export default async function Page({ params }: PageProps<"/t/[slug]/home">) {
  const { slug } = await params;
  return <Home key={slug} slug={slug} />;
}
