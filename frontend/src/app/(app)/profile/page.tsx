import type { Metadata } from "next";
import { ProfileView } from "@/components/profile";

export const metadata: Metadata = { title: "My profile" };

export default function Page() {
  return <ProfileView />;
}
