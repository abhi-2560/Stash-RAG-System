"use client"; // it hands an icon to a client component

import { FileQuestion } from "lucide-react";
import Link from "next/link";
import { Message } from "@/components/states";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main>
      <Message
        icon={FileQuestion}
        title="This page doesn't exist"
        action={
          <Button asChild variant="outline">
            <Link href="/">Go to the home page</Link>
          </Button>
        }
      />
    </main>
  );
}
