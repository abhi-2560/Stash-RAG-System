import type { Metadata } from "next";
import { OrganizationOverview } from "@/components/admin";

export const metadata: Metadata = { title: "Organization" };

// The (app) layout's Suspense boundary covers waiting for params.
export default async function Page({ params }: PageProps<"/admin/organizations/[slug]">) {
  const { slug } = await params;
  return <OrganizationOverview key={slug} slug={slug} />;
}
