import Link from "next/link";
import { Message } from "@/components/states";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main>
      <Message
        title="This page doesn't exist"
        action={
          <Button asChild variant="outline">
            <Link href="/">Go to the start page</Link>
          </Button>
        }
      />
    </main>
  );
}
