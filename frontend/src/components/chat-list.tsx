"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, MessageSquare, Pencil, Plus } from "lucide-react";
import { useState, type FormEvent, type MouseEvent } from "react";
import { ErrorText } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { unwrap, useApi } from "@/lib/api";
import { keys, type Conversation } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Props = {
  chats: Conversation[];
  activeId: string | null;
  onOpen: (id: string | null) => void;
};

/** A plain click switches chats in place. With Cmd, Ctrl or Shift, the browser follows the
 * link, to a new tab or window. */
function openHere(event: MouseEvent, open: () => void) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  open();
}

function grouped(chats: Conversation[]) {
  const today = new Date().toDateString();
  const isToday = (chat: Conversation) => new Date(chat.updatedAt).toDateString() === today;
  return [
    ["Today", chats.filter(isToday)],
    ["Earlier", chats.filter((chat) => !isToday(chat))],
  ].filter(([, group]) => group.length > 0) as [string, Conversation[]][];
}

/** Your chats, beside the conversation on a wide screen. */
export function ChatSidebar({ chats, activeId, onOpen }: Props) {
  return (
    <aside className="bg-card/60 sticky top-0 hidden h-[calc(100dvh-3.25rem)] w-64 shrink-0 flex-col gap-5 self-start overflow-y-auto border-r px-3 py-5 xl:flex">
      <Button variant="outline" className="shrink-0 justify-start" onClick={() => onOpen(null)}>
        <Plus /> New chat
      </Button>
      <nav aria-label="Your chats" className="space-y-4">
        {grouped(chats).map(([label, group]) => (
          <div key={label}>
            <p className="text-muted-foreground px-3 pb-1 text-xs font-medium">{label}</p>
            <ul className="space-y-0.5">
              {group.map((chat) => (
                <li key={chat.id}>
                  <a
                    href={`?c=${chat.id}`}
                    aria-current={chat.id === activeId ? "true" : undefined}
                    title={chat.title}
                    onClick={(event) => openHere(event, () => onOpen(chat.id))}
                    className={cn(
                      "focus-visible:ring-ring block truncate rounded-lg px-3 py-2 text-left text-sm transition-colors outline-none focus-visible:ring-2",
                      chat.id === activeId
                        ? "bg-accent text-accent-foreground font-medium"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    {chat.title}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
    </aside>
  );
}

/** The same, as a menu, where there is no room for a second sidebar. */
export function ChatMenu({ chats, activeId, onOpen }: Props) {
  return (
    <div className="flex gap-2 xl:hidden">
      {chats.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline">
              <MessageSquare /> Chats <ChevronDown className="text-muted-foreground" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-h-80 w-64 overflow-y-auto">
            {chats.map((chat) => (
              <DropdownMenuItem
                key={chat.id}
                asChild
                className={cn(chat.id === activeId && "bg-secondary")}
              >
                <a
                  href={`?c=${chat.id}`}
                  onClick={(event) => openHere(event, () => onOpen(chat.id))}
                >
                  <span className="truncate">{chat.title}</span>
                </a>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      <Button variant="outline" onClick={() => onOpen(null)}>
        <Plus /> New chat
      </Button>
    </div>
  );
}

/** The open chat's name, which its owner can change. */
export function ChatTitle({ slug, chat }: { slug: string; chat: Conversation }) {
  const api = useApi();
  const queries = useQueryClient();
  const [name, setName] = useState<string | null>(null); // while renaming
  const rename = useMutation({
    mutationFn: (title: string) =>
      unwrap(
        api.PATCH("/tenants/{tenant_slug}/conversations/{conversation_id}", {
          params: { path: { tenant_slug: slug, conversation_id: chat.id } },
          body: { title },
        }),
      ),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: keys.conversations(slug) });
      setName(null);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (name?.trim()) rename.mutate(name.trim());
  }

  if (name === null) {
    return (
      <div className="mt-6 flex items-center gap-1 border-b pb-2">
        <p className="min-w-0 truncate text-sm font-medium" title={chat.title}>
          {chat.title}
        </p>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Rename this chat"
          title="Rename"
          onClick={() => {
            rename.reset();
            setName(chat.title);
          }}
        >
          <Pencil />
        </Button>
      </div>
    );
  }
  return (
    <div className="mt-6 border-b pb-2">
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        <Input
          aria-label="Chat name"
          autoFocus
          required
          maxLength={200}
          autoComplete="off"
          className="min-w-40 flex-1"
          value={name}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={(event) => event.key === "Escape" && setName(null)}
        />
        <Button type="submit" disabled={!name.trim() || rename.isPending}>
          Save
        </Button>
        <Button type="button" variant="ghost" onClick={() => setName(null)}>
          Cancel
        </Button>
      </form>
      {rename.error && <ErrorText error={rename.error} />}
    </div>
  );
}
