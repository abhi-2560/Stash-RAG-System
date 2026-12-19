"use client";

import { useMutation } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useState, type ReactNode } from "react";
import { ErrorText } from "@/components/states";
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

/** What a dialog is about. The item is kept while the dialog fades out, so that its text
 * doesn't change under the reader's eyes. */
export function useDialog<T>() {
  const [{ item, open }, set] = useState<{ item: T | null; open: boolean }>({
    item: null,
    open: false,
  });
  return {
    item,
    open,
    show: (item: T) => set({ item, open: true }),
    close: () => set((state) => ({ ...state, open: false })),
  };
}

/** Asks before something that can't be undone. Stays open until the action has worked. */
export function ConfirmDialog({
  open,
  title,
  description,
  confirm,
  cancel,
  disabled = false,
  action,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  description: string;
  confirm: string;
  cancel: string;
  disabled?: boolean;
  action: () => Promise<unknown>;
  onClose: () => void;
  children?: ReactNode;
}) {
  const run = useMutation({ mutationFn: action, onSuccess: onClose });

  function close() {
    run.reset();
    onClose();
  }

  return (
    <AlertDialog open={open} onOpenChange={(next) => !next && !run.isPending && close()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        {children}
        {run.error && <ErrorText error={run.error} />}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={run.isPending}>{cancel}</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={disabled || run.isPending}
            onClick={(event) => {
              event.preventDefault(); // stay open until it worked
              run.mutate();
            }}
          >
            {run.isPending && <LoaderCircle className="motion-safe:animate-spin" />}
            {confirm}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
