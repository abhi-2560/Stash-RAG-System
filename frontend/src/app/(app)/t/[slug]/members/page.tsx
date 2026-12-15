import type { Metadata } from "next";
import { OrgMembers } from "@/components/people";

export const metadata: Metadata = { title: "Members" };

// The (app) layout's Suspense boundary covers waiting for params.
export default async function Page({ params }: PageProps<"/t/[slug]/members">) {
  const { slug } = await params;
  return <OrgMembers key={slug} slug={slug} />;
}
