"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  ExternalLink,
  FileText,
  FileUp,
  LoaderCircle,
  RotateCw,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { ConfirmDialog, useDialog } from "@/components/confirm-dialog";
import { Card, Page, PageHeader, StatusBadge } from "@/components/page";
import { OrgTabs } from "@/components/shell";
import { EmptyState, ErrorText, IconTile, InlineError, LoadError } from "@/components/states";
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
import { ApiError, unwrap, useApi, type Document } from "@/lib/api";
import { timeAgo, UPLOAD_EXTENSIONS, uploadProblem } from "@/lib/format";
import { isViewable, useOpenDocument } from "@/lib/open-document";
import { isWorking, keys, useCanEditDocuments, useDocuments } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function Documents({ slug }: { slug: string }) {
  const api = useApi();
  const queries = useQueryClient();
  const documents = useDocuments(slug);
  const canEdit = useCanEditDocuments();
  const toDelete = useDialog<Document>();

  async function remove() {
    if (!toDelete.item) return;
    await unwrap(
      api.DELETE("/tenants/{tenant_slug}/documents/{document_id}", {
        params: { path: { tenant_slug: slug, document_id: toDelete.item.id } },
      }),
    );
    await queries.invalidateQueries({ queryKey: keys.documents(slug) });
  }

  if (documents.error && !documents.data) {
    return <LoadError error={documents.error} retry={() => documents.refetch()} />;
  }
  return (
    <>
      <OrgTabs slug={slug} />
      <Page>
        <PageHeader
          title="Documents"
          description={
            canEdit
              ? "The files that questions are answered from. PDF, Word, HTML or Markdown."
              : "The files that your answers come from. Your org admins keep them up to date."
          }
        />
        {canEdit && <Upload slug={slug} />}
        {!documents.data ? (
          <div className="space-y-2">
            <Skeleton className="h-14" />
            <Skeleton className="h-14" />
          </div>
        ) : documents.data.length === 0 ? (
          <Card>
            <EmptyState icon={FileText}>
              {canEdit
                ? "No documents yet. The ones you add will be listed here."
                : "No documents yet. Your org admins add the documents that questions are answered from."}
            </EmptyState>
          </Card>
        ) : (
          <ul className="bg-card divide-y overflow-hidden rounded-xl border shadow-xs">
            {documents.data.map((document) => (
              <Row
                key={document.id}
                slug={slug}
                document={document}
                onDelete={canEdit ? () => toDelete.show(document) : undefined}
              />
            ))}
          </ul>
        )}
        <ConfirmDialog
          open={toDelete.open}
          title={`Delete “${toDelete.item?.title}”?`}
          description="It will no longer be used for answers. This can't be undone."
          confirm="Delete document"
          cancel="Keep document"
          action={remove}
          onClose={toDelete.close}
        />
      </Page>
    </>
  );
}

function Row({
  slug,
  document,
  onDelete,
}: {
  slug: string;
  document: Document;
  /** Only for people who may change documents: it also offers retrying. */
  onDelete?: () => void;
}) {
  const api = useApi();
  const queries = useQueryClient();
  const original = useOpenDocument(slug);
  const retry = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/tenants/{tenant_slug}/documents/{document_id}/retry", {
          params: { path: { tenant_slug: slug, document_id: document.id } },
        }),
      ),
    onSettled: () => queries.invalidateQueries({ queryKey: keys.documents(slug) }),
  });
  const error = original.error ?? retry.error;

  return (
    <li className="hover:bg-muted/40 flex items-center gap-3 px-3 py-3.5 transition-colors sm:gap-4 sm:px-5">
      <span className="bg-secondary text-secondary-foreground flex size-10 shrink-0 items-center justify-center rounded-lg font-mono text-[0.625rem] font-medium uppercase sm:size-11">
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
            {isWorking(document) && (
              <LoaderCircle className="size-3.5 shrink-0 motion-safe:animate-spin" />
            )}
            {document.status === "pending" && "Waiting to be processed"}
            {document.status === "processing" && "Reading the document"}
            {document.status === "ready" && `Added ${timeAgo(document.createdAt)}`}
            {isWorking(document) && document.replaceOlder && " · replaces the older version"}
          </p>
        )}
        {document.status === "failed" && onDelete && (
          <Button
            variant="outline"
            size="sm"
            className="mt-1.5"
            disabled={retry.isPending}
            aria-label={`Retry ${document.title}`}
            onClick={() => retry.mutate()}
          >
            <RotateCw />
            Retry
          </Button>
        )}
        {error && <ErrorText error={error} />}
      </div>
      <StatusBadge status={document.status as "pending" | "processing" | "ready" | "failed"} />
      <div className="text-muted-foreground flex shrink-0 max-sm:flex-col">
        <Button
          variant="ghost"
          size="icon"
          disabled={original.isPending}
          title={isViewable(document) ? "Open the file" : "Download the file"}
          aria-label={`${isViewable(document) ? "Open" : "Download"} ${document.title}`}
          onClick={() => original.open(document)}
        >
          {isViewable(document) ? <ExternalLink /> : <Download />}
        </Button>
        {onDelete && (
          <Button
            variant="ghost"
            size="icon"
            title="Delete"
            className="hover:text-destructive hover:bg-destructive/10"
            aria-label={`Delete ${document.title}`}
            onClick={onDelete}
          >
            <Trash2 />
          </Button>
        )}
      </div>
    </li>
  );
}

type Failure = { id: number; name: string; message: string };
let nextFailure = 0;

type Choice = "reject" | "replace" | "keep";
type Job = { file: File; sameName: Choice };

/** Browsers then ask before the page is closed or reloaded. */
function warnBeforeLeaving(event: BeforeUnloadEvent) {
  event.preventDefault();
}

function Upload({ slug }: { slug: string }) {
  const api = useApi();
  const queries = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const waiting = useRef<Job[]>([]);
  const running = useRef(false);
  const [progress, setProgress] = useState<{ name: string; left: number } | null>(null);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [dragging, setDragging] = useState(false);
  const sameName = useDialog<File[]>();

  function send({ file, sameName }: Job) {
    return unwrap(
      api.POST("/tenants/{tenant_slug}/documents", {
        params: { path: { tenant_slug: slug } },
        body: { file: file as unknown as string, sameName }, // the generated type has no File
        bodySerializer: () => {
          const form = new FormData();
          form.append("file", file);
          form.append("sameName", sameName);
          return form;
        },
      }),
    );
  }

  async function upload(files: File[], choice: Choice = "reject") {
    waiting.current.push(...files.map((file) => ({ file, sameName: choice })));
    if (running.current) {
      // The loop below is still going and will get to these.
      setProgress((now) => now && { ...now, left: waiting.current.length });
      return;
    }
    if (waiting.current.length === 0) return;
    running.current = true;
    window.addEventListener("beforeunload", warnBeforeLeaving);
    setFailures([]);
    const taken: File[] = [];
    // One at a time, so that a slow connection isn't shared between files.
    for (let job = waiting.current.shift(); job; job = waiting.current.shift()) {
      const { file } = job;
      setProgress({ name: file.name, left: waiting.current.length });
      try {
        const problem = uploadProblem(file);
        if (problem) throw new Error(problem);
        await send(job);
        await queries.invalidateQueries({ queryKey: keys.documents(slug) });
      } catch (error) {
        if (error instanceof ApiError && error.code === "name_taken") {
          taken.push(file); // asked about once the others are done
        } else {
          const { message } = error as Error;
          setFailures((all) => [...all, { id: nextFailure++, name: file.name, message }]);
        }
      }
    }
    running.current = false;
    window.removeEventListener("beforeunload", warnBeforeLeaving);
    setProgress(null);
    if (taken.length > 0) sameName.show(taken);
  }

  // The whole page accepts files. Next to a small target, browsers would open the file instead
  // and leave the app.
  const onDrag = useEffectEvent((event: DragEvent) => {
    if (!event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    setDragging(event.type === "dragover");
    if (event.type === "drop") void upload([...event.dataTransfer.files]);
  });
  useEffect(() => {
    const drag = (event: DragEvent) => onDrag(event);
    const leave = (event: DragEvent) => {
      if (!event.relatedTarget) setDragging(false); // out of the window, not onto a child
    };
    window.addEventListener("dragover", drag);
    window.addEventListener("drop", drag);
    window.addEventListener("dragleave", leave);
    return () => {
      window.removeEventListener("dragover", drag);
      window.removeEventListener("drop", drag);
      window.removeEventListener("dragleave", leave);
    };
  }, []);

  return (
    <section aria-label="Add documents" className="space-y-3">
      <div
        className={cn(
          "border-input bg-card/60 flex flex-wrap items-center gap-4 rounded-xl border-[1.5px] border-dashed p-5 transition-colors sm:p-6",
          dragging && "border-primary bg-accent",
        )}
      >
        <IconTile icon={UploadCloud} />
        <div className="min-w-0 flex-1 basis-48">
          <p className="font-medium wrap-anywhere" aria-live="polite">
            {progress
              ? `Uploading ${progress.name}${progress.left > 0 ? ` and ${progress.left} more` : ""}`
              : "Drop files here"}
          </p>
          <p className="text-muted-foreground text-sm">PDF, DOCX, HTML, or Markdown, up to 25 MB</p>
        </div>
        <Button onClick={() => input.current?.click()}>
          {progress ? <LoaderCircle className="motion-safe:animate-spin" /> : <FileUp />}
          {progress ? "Add more files" : "Choose files"}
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
        <div role="alert" className="border-destructive/30 bg-destructive/5 rounded-xl border p-3">
          <ul className="space-y-1 text-sm">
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
        </div>
      )}
      <SameNameDialog
        files={sameName.item ?? []}
        open={sameName.open}
        onClose={sameName.close}
        onChoose={(choice) => void upload(sameName.item ?? [], choice)}
      />
    </section>
  );
}

function SameNameDialog({
  files,
  open,
  onClose,
  onChoose,
}: {
  files: File[];
  open: boolean;
  onClose: () => void;
  onChoose: (choice: Choice) => void;
}) {
  const one = files.length === 1;
  return (
    <AlertDialog open={open} onOpenChange={(next) => !next && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {one ? `“${files[0].name}” already exists` : `${files.length} files already exist`}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {one ? "A document with this name" : "Documents with these names"} but different content{" "}
            {one ? "is" : "are"} already here. If you replace {one ? "it" : "them"}, the old version
            is used until the new one is ready, then deleted. If you keep both, answers can come
            from either.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {!one && (
          <ul className="max-h-40 list-disc overflow-y-auto pl-5 text-sm wrap-anywhere">
            {files.map((file, index) => (
              <li key={index}>{file.name}</li>
            ))}
          </ul>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel>Don&apos;t upload</AlertDialogCancel>
          <AlertDialogAction variant="outline" onClick={() => onChoose("keep")}>
            Keep both
          </AlertDialogAction>
          <AlertDialogAction onClick={() => onChoose("replace")}>Replace</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
