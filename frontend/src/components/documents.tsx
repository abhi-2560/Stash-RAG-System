"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileUp, LoaderCircle, Trash2, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { InlineError, LoadError } from "@/components/states";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi, type Document } from "@/lib/api";
import { timeAgo, UPLOAD_EXTENSIONS, uploadProblem } from "@/lib/format";
import { keys, useDocuments } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function Documents({ slug }: { slug: string }) {
  const documents = useDocuments(slug);
  const [toDelete, setToDelete] = useState<Document | null>(null);

  if (documents.error && !documents.data) {
    return <LoadError error={documents.error} retry={() => documents.refetch()} />;
  }
  return (
    <main className="mx-auto max-w-4xl space-y-6 px-4 py-8">
      <h1 className="text-xl font-semibold">Documents</h1>
      <Upload slug={slug} />
      {!documents.data ? (
        <div className="space-y-2">
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
        </div>
      ) : documents.data.length === 0 ? (
        <p className="text-muted-foreground py-8 text-center">
          No documents yet. The ones you add will be listed here.
        </p>
      ) : (
        <ul className="divide-y border-y">
          {documents.data.map((document) => (
            <Row key={document.id} document={document} onDelete={() => setToDelete(document)} />
          ))}
        </ul>
      )}
      <DeleteDialog slug={slug} document={toDelete} onClose={() => setToDelete(null)} />
    </main>
  );
}

function Row({ document, onDelete }: { document: Document; onDelete: () => void }) {
  const working = document.status === "pending" || document.status === "processing";
  return (
    <li className="flex items-center gap-3 py-3">
      <span className="bg-muted text-muted-foreground w-13 shrink-0 rounded-sm py-1 text-center font-mono text-xs uppercase">
        {document.docType}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium" title={document.title}>
          {document.title}
        </p>
        {document.status === "failed" ? (
          <InlineError>{document.error ?? "This file could not be processed."}</InlineError>
        ) : (
          <p className="text-muted-foreground flex items-center gap-1.5 text-sm">
            {working && <LoaderCircle className="size-3.5 motion-safe:animate-spin" />}
            {document.status === "pending" && "Waiting to be processed"}
            {document.status === "processing" && "Reading the document"}
            {document.status === "ready" && `Ready · added ${timeAgo(document.createdAt)}`}
          </p>
        )}
      </div>
      <Button
        variant="ghost"
        size="icon"
        aria-label={`Delete ${document.title}`}
        onClick={onDelete}
      >
        <Trash2 />
      </Button>
    </li>
  );
}

type Failure = { id: number; name: string; message: string };
let nextFailure = 0;

function Upload({ slug }: { slug: string }) {
  const api = useApi();
  const queries = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [queue, setQueue] = useState<{ name: string; left: number } | null>(null);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [dragging, setDragging] = useState(false);

  async function upload(files: File[]) {
    if (queue || files.length === 0) return;
    setFailures([]);
    // One at a time: the server processes them one after another anyway.
    for (const [index, file] of files.entries()) {
      setQueue({ name: file.name, left: files.length - index });
      try {
        const problem = uploadProblem(file);
        if (problem) throw new Error(problem);
        await unwrap(
          api.POST("/tenants/{tenant_slug}/documents", {
            params: { path: { tenant_slug: slug } },
            body: { file: file as unknown as string }, // the generated type has no File
            bodySerializer: () => {
              const form = new FormData();
              form.append("file", file);
              return form;
            },
          }),
        );
        await queries.invalidateQueries({ queryKey: keys.documents(slug) });
      } catch (error) {
        const { message } = error as Error;
        setFailures((all) => [...all, { id: nextFailure++, name: file.name, message }]);
      }
    }
    setQueue(null);
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    void upload([...event.dataTransfer.files]);
  }

  return (
    <section aria-label="Add documents" className="space-y-3">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          "border-input flex flex-wrap items-center justify-between gap-4 rounded-xl border border-dashed p-5",
          dragging && "border-primary bg-accent",
        )}
      >
        <div>
          <p className="font-medium">
            {queue
              ? `Uploading ${queue.name}${queue.left > 1 ? ` and ${queue.left - 1} more` : ""}`
              : "Drop files here"}
          </p>
          <p className="text-muted-foreground text-sm">PDF, DOCX, HTML, or Markdown, up to 25 MB</p>
        </div>
        <Button disabled={queue !== null} onClick={() => input.current?.click()}>
          {queue ? <LoaderCircle className="motion-safe:animate-spin" /> : <FileUp />}
          Choose files
        </Button>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          aria-label="Files to upload"
          accept={UPLOAD_EXTENSIONS.join(",")}
          onChange={(event) => {
            const files = [...(event.target.files ?? [])];
            event.target.value = ""; // so the same file can be chosen again
            void upload(files);
          }}
        />
      </div>
      {failures.length > 0 && (
        <ul role="alert" className="space-y-1 text-sm">
          {failures.map((failure) => (
            <li key={failure.id} className="flex items-start gap-2">
              <span className="min-w-0 flex-1 break-words">
                <span className="font-medium">{failure.name}</span>{" "}
                <span className="text-destructive">{failure.message}</span>
              </span>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Dismiss the message about ${failure.name}`}
                onClick={() => setFailures((all) => all.filter((f) => f.id !== failure.id))}
              >
                <X />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function DeleteDialog({
  slug,
  document,
  onClose,
}: {
  slug: string;
  document: Document | null;
  onClose: () => void;
}) {
  const api = useApi();
  const queries = useQueryClient();
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/tenants/{tenant_slug}/documents/{document_id}", {
          params: { path: { tenant_slug: slug, document_id: id } },
        }),
      ),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: keys.documents(slug) });
      close();
    },
  });

  function close() {
    remove.reset();
    onClose();
  }

  return (
    <AlertDialog open={document !== null} onOpenChange={(open) => !open && close()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete “{document?.title}”?</AlertDialogTitle>
          <AlertDialogDescription>
            It will no longer be used for answers. This can&apos;t be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {remove.error && <InlineError>{remove.error.message}</InlineError>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={remove.isPending}>Keep document</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={remove.isPending}
            onClick={(event) => {
              event.preventDefault(); // stay open until it worked
              if (document) remove.mutate(document.id);
            }}
          >
            Delete document
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
