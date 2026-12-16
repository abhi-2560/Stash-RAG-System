import type { Metadata } from "next";
import { Organizations } from "@/components/admin";

export const metadata: Metadata = { title: "Organizations" };

export default function Page() {
  return <Organizations />;
}
