"use client";

import { useMutation } from "@tanstack/react-query";
import { unwrap, useApi, type Document } from "./api";

// Shown in a new tab. Anything else is downloaded: above all HTML, which could otherwise run
// its scripts as if they were part of this app.
const VIEWABLE: Record<string, string> = {
  pdf: "application/pdf",
  md: "text/plain;charset=utf-8",
};

export const isViewable = (document: Document) => document.docType in VIEWABLE;

/** Opens the file as it was uploaded. Call open() directly in a click handler. */
export function useOpenDocument(slug: string) {
  const api = useApi();
  const { mutate, isPending, error } = useMutation({
    mutationFn: async ({ document, tab, page }: Opening) => {
      try {
        const data = await unwrap(
          api.GET("/tenants/{tenant_slug}/documents/{document_id}/file", {
            params: { path: { tenant_slug: slug, document_id: document.id } },
            parseAs: "blob",
          }),
        );
        show(new Blob([data as Blob], { type: VIEWABLE[document.docType] }), document, tab, page);
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
  });

  function open(document: Document, page?: number | null) {
    // The tab must be opened during the click. After waiting for the file, browsers block it.
    const tab = isViewable(document) ? window.open("", "_blank") : null;
    if (tab) tab.opener = null;
    mutate({ document, tab, page });
  }

  return { open, isPending, error };
}

type Opening = { document: Document; tab: Window | null; page?: number | null };

function show(file: Blob, { title, docType }: Document, tab: Window | null, page?: number | null) {
  const url = URL.createObjectURL(file);
  if (tab) {
    tab.location.href = page ? `${url}#page=${page}` : url;
  } else {
    const link = document.createElement("a");
    link.href = url;
    link.download = `${title}.${docType}`;
    link.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
